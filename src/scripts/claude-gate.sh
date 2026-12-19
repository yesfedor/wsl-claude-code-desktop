#!/usr/bin/env bash
# Event-driven gate & runner для изолированного netns claude-vpn.
# Использование:
#   claude-gate.sh verify-probe      — проверить claude.ai/cdn-cgi/trace через probe SOCKS5 (127.0.0.1:10899)
#   claude-gate.sh verify-and-open   — проверить trace и ТОЛЬКО при совпадении открыть маршрут default в claude-vpn
#   claude-gate.sh close             — немедленно закрыть маршрут default в claude-vpn
#   claude-gate.sh verify-netns      — проверить trace напрямую изнутри claude-vpn
#   claude-gate.sh desktop           — проверить trace и запустить Claude Desktop через WSLg внутри claude-vpn
#   claude-gate.sh run <cmd...>      — проверить trace и выполнить любую команду внутри claude-vpn
#   claude-gate.sh status            — показать статус сервисов, trace и последние строки лога мини-ТСПУ
#   claude-gate.sh reset-id [--with-opera] — очистить .claude / Claude Desktop и перегенерировать machine-id (UUID ОС)

set -euo pipefail

ENV_FILE="/etc/claude-guard/config.env"
NS="claude-vpn"
TUN_DEV="tun-claude"
PROBE_SOCKS="socks5h://127.0.0.1:10899"
TRACE_URL="https://claude.ai/cdn-cgi/trace"
LOG_FILE="/var/log/claude-guard/sing-box.log"

load_env_safe() {
  local file="$1"
  [ -f "$file" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      ''|'#'*) continue ;;
    esac
    if [[ "$line" == *=* ]]; then
      local key="${line%%=*}"
      local val="${line#*=}"
      key="$(printf '%s' "$key" | tr -d '[:space:]')"
      val="${val#\"}" ; val="${val%\"}"
      val="${val#\'}" ; val="${val%\'}"
      [ -n "$key" ] && export "${key}=${val}"
    fi
  done < "$file"
}

load_env_safe "$ENV_FILE"

WSL_USER="${WSL_USER:-ubuntu}"
EXPECTED_IP="${EXPECTED_IP:-}"
EXPECTED_LOC="${EXPECTED_LOC:-US}"
EXPECTED_REGION="${EXPECTED_REGION:-}"
EXPECTED_CITY="${EXPECTED_CITY:-}"
EXPECTED_COLO="${EXPECTED_COLO:-}"
TIMEZONE="${TIMEZONE:-auto}"
LOCALE="${LOCALE:-en_US.UTF-8}"
GUI_BACKEND="${GUI_BACKEND:-x11}"
FS_ACCESS_MODE="${FS_ACCESS_MODE:-trusted}"
TRUSTED_MOUNTS="${TRUSTED_MOUNTS:-}"
TZ_RUNTIME_FILE="/run/claude-guard.tz"
GEO_RUNTIME_FILE="/run/claude-guard.geo"
TRACE_RUNTIME_FILE="/run/claude-guard.trace"
ERR_RUNTIME_FILE="/etc/claude-guard/last-error"
ACTIVE_MOUNTS_FILE="/var/lib/claude-guard/active-mounts"

record_gate_fail() {
  local msg="$1"
  mkdir -p /etc/claude-guard
  printf '%s\n' "$msg" > "$ERR_RUNTIME_FILE" 2>/dev/null || true
  echo "[GATE FAIL] $msg" >&2
}

get_service_state() {
  local st
  st="$(systemctl is-active "$1" 2>/dev/null || true)"
  st="$(printf '%s' "$st" | head -n 1 | tr -d '\r')"
  echo "${st:-inactive}"
}

print_vpn_diagnostics() {
  local err="" j=""
  if [ -s "$ERR_RUNTIME_FILE" ]; then
    err="$(head -n 1 "$ERR_RUNTIME_FILE" | tr -d '\r')"
  fi
  if [ -z "$err" ]; then
    j="$(journalctl -u sing-box-claude.service -n 30 --no-pager -o cat 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g' || true)"
    err="$(printf '%s\n' "$j" | grep '\[GATE FAIL\]' | tail -n 1 || true)"
    [ -z "$err" ] && err="$(printf '%s\n' "$j" | grep -v 'did not closed properly' | grep -E 'FATAL|ERROR' | tail -n 1 || true)"
  fi
  if [ -z "$err" ]; then
    err="$(journalctl -u xray-claude.service -n 20 --no-pager -o cat 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g' | grep -iE 'failed|error|fatal' | tail -n 1 || true)"
  fi
  if [ -n "$err" ]; then
    err="${err#\[GATE FAIL\] }"
    echo "  Причина: $err"
    echo "[GATE FAIL] $err" >&2
  else
    echo "  Причина не зафиксирована в журнале — проверьте VPN-ссылку и доступность сервера."
    echo "[GATE FAIL] VPN-сервис не запустился (проверьте VPN_URI и доступность сервера)" >&2
  fi
}

sync_geo_and_timezone() {
  local raw="" got_country="" got_region="" got_city="" detected_tz=""

  # 1. Пробуем ipinfo.io/json (быстрый, даёт country/region/city/timezone одним запросом)
  raw="$(curl -4 -fsS --max-time 6 --proxy "$PROBE_SOCKS" https://ipinfo.io/json 2>/dev/null || true)"
  if [ -n "$raw" ] && printf '%s' "$raw" | jq -e '.ip' >/dev/null 2>&1; then
    got_country="$(printf '%s' "$raw" | jq -r '.country // empty')"
    got_region="$(printf '%s' "$raw" | jq -r '.region // empty')"
    got_city="$(printf '%s' "$raw" | jq -r '.city // empty')"
    detected_tz="$(printf '%s' "$raw" | jq -r '.timezone // empty')"
  else
    # 2. Фоллбэк: ipwho.is
    raw="$(curl -4 -fsS --max-time 6 --proxy "$PROBE_SOCKS" https://ipwho.is/ 2>/dev/null || true)"
    if [ -n "$raw" ] && printf '%s' "$raw" | jq -e '.success == true' >/dev/null 2>&1; then
      got_country="$(printf '%s' "$raw" | jq -r '.country_code // empty')"
      got_region="$(printf '%s' "$raw" | jq -r '.region // empty')"
      got_city="$(printf '%s' "$raw" | jq -r '.city // empty')"
      detected_tz="$(printf '%s' "$raw" | jq -r '.timezone.id // empty')"
    fi
  fi

  # Проверка ожидаемого штата/региона и города (без учёта регистра), если заданы в .env
  if [ -n "$EXPECTED_REGION" ]; then
    if [ -z "$got_region" ]; then
      record_gate_fail "Не удалось определить регион/штат по IP (ожидали: $EXPECTED_REGION)"
      return 1
    fi
    if [ "${got_region,,}" != "${EXPECTED_REGION,,}" ]; then
      record_gate_fail "Регион/штат не совпадает! Ожидали: $EXPECTED_REGION, получили: $got_region (city=$got_city, country=$got_country)"
      return 1
    fi
  fi

  if [ -n "$EXPECTED_CITY" ]; then
    if [ -z "$got_city" ]; then
      record_gate_fail "Не удалось определить город по IP (ожидали: $EXPECTED_CITY)"
      return 1
    fi
    if [ "${got_city,,}" != "${EXPECTED_CITY,,}" ]; then
      record_gate_fail "Город не совпадает! Ожидали: $EXPECTED_CITY, получили: $got_city (region=$got_region, country=$got_country)"
      return 1
    fi
  fi

  # Синхронизируем часовой пояс (auto = из Geo-IP)
  local target_tz="$TIMEZONE"
  if [ "$target_tz" = "auto" ] || [ -z "$target_tz" ]; then
    if [ -n "$detected_tz" ] && [ -f "/usr/share/zoneinfo/${detected_tz}" ]; then
      target_tz="$detected_tz"
    else
      target_tz="America/New_York"
      echo "[GATE WARN] Не удалось определить TZ по IP, использую fallback: $target_tz" >&2
    fi
  fi

  if [ -f "/usr/share/zoneinfo/${target_tz}" ]; then
    ln -snf "/usr/share/zoneinfo/${target_tz}" /etc/localtime
    echo "$target_tz" > /etc/timezone
    echo "$target_tz" > "$TZ_RUNTIME_FILE"
  fi

  local geo_line="[GATE GEO] country=${got_country:-?} | region=${got_region:-?} | city=${got_city:-?} | tz=${target_tz}"
  echo "$geo_line" > "$GEO_RUNTIME_FILE"
  echo "$geo_line"
  return 0
}

check_trace_output() {
  local trace="$1"
  local got_ip got_loc got_colo
  got_ip="$(printf '%s\n' "$trace" | awk -F= '$1=="ip"{print $2}')"
  got_loc="$(printf '%s\n' "$trace" | awk -F= '$1=="loc"{print $2}')"
  got_colo="$(printf '%s\n' "$trace" | awk -F= '$1=="colo"{print $2}')"

  if [ -z "$got_ip" ] || [ -z "$got_loc" ]; then
    record_gate_fail "Пустой или некорректный ответ от $TRACE_URL"
    return 1
  fi

  if [ -n "$EXPECTED_IP" ] && [ "$got_ip" != "$EXPECTED_IP" ]; then
    record_gate_fail "IP не совпадает! Ожидали: $EXPECTED_IP, получили: $got_ip (loc=$got_loc, colo=$got_colo)"
    return 1
  fi

  if [ -n "$EXPECTED_LOC" ] && [ "$got_loc" != "$EXPECTED_LOC" ]; then
    record_gate_fail "Страна (LOC) не совпадает! Ожидали: $EXPECTED_LOC, получили: $got_loc (ip=$got_ip, colo=$got_colo)"
    return 1
  fi

  if [ -n "$EXPECTED_COLO" ] && [ "$got_colo" != "$EXPECTED_COLO" ]; then
    record_gate_fail "CF colo не совпадает! Ожидали: $EXPECTED_COLO, получили: $got_colo (ip=$got_ip, loc=$got_loc)"
    return 1
  fi

  printf '%s|%s|%s\n' "$got_ip" "$got_loc" "$got_colo" > "$TRACE_RUNTIME_FILE" 2>/dev/null || true
  echo "[GATE OK] ip=$got_ip loc=$got_loc colo=$got_colo"
  return 0
}

cmd_close() {
  ip -n "$NS" route del default 2>/dev/null || true
  ip -n "$NS" -6 route flush all 2>/dev/null || true
}

cmd_bypass_host_tun() {
  # В WSL mirrored-режиме v2rayN/Hiddify TUN виден как eth1 со сплит-маршрутами,
  # а реальная сетевая карта — в `default via <GW> dev <DEV>`.
  # Пускаем IPv4 нашего VPN-сервера напрямую через физический шлюз мимо TUN-адаптера Windows!
  local srv_ip="${VPN_SERVER_IP:-}"
  if [ -z "$srv_ip" ] && [ -f /etc/xray/config.json ]; then
    srv_ip="$(jq -r '.outbounds[0].settings.vnext[0].address // empty' /etc/xray/config.json 2>/dev/null || true)"
  fi
  if [ -z "$srv_ip" ] && [ -f /etc/sing-box/config.json ]; then
    srv_ip="$(jq -r '.outbounds[0].server // empty' /etc/sing-box/config.json 2>/dev/null || true)"
  fi
  if [ -z "$srv_ip" ] || [ "$srv_ip" = "127.0.0.1" ]; then
    return 0
  fi

  local phys_gw phys_dev
  phys_gw="$(ip -4 route show default | awk '$2=="via"{print $3; exit}')"
  phys_dev="$(ip -4 route show default | awk '$2=="via"{print $5; exit}')"

  if [ -n "$phys_gw" ] && [ -n "$phys_dev" ]; then
    ip -4 route replace "${srv_ip}/32" via "$phys_gw" dev "$phys_dev" onlink 2>/dev/null || true
    echo "[GATE ROUTE] ${srv_ip}/32 -> via ${phys_gw} dev ${phys_dev} (мимо Windows TUN)"
  fi
}

ensure_vpn_started() {
  local mode
  mode="$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)"
  if [ "$mode" = "xray" ]; then
    if ! systemctl is-active --quiet xray-claude.service; then
      echo "==> Запускаю xray-claude.service..."
      if ! systemctl start xray-claude.service; then
        echo "--- Причина ошибки xray-claude.service (journalctl) ---" >&2
        journalctl -u xray-claude.service -n 12 --no-pager -o cat >&2 || true
        return 1
      fi
    fi
  fi
  if ! systemctl is-active --quiet sing-box-claude.service; then
    echo "==> Запускаю sing-box-claude.service..."
    if ! systemctl start sing-box-claude.service; then
      echo "--- Причина ошибки sing-box-claude.service (journalctl) ---" >&2
      journalctl -u sing-box-claude.service -n 12 --no-pager -o cat >&2 || true
      return 1
    fi
  fi
}

cmd_verify_probe() {
  local attempt trace
  for attempt in 1 2 3 4 5 6; do
    if trace="$(curl -4 -fsS --max-time 8 --proxy "$PROBE_SOCKS" "$TRACE_URL" 2>/dev/null)"; then
      check_trace_output "$trace"
      return $?
    fi
    sleep 1
  done
  record_gate_fail "Нет ответа от $TRACE_URL через VPN-туннель ($PROBE_SOCKS) — проверьте VPN-ссылку и сервер"
  return 1
}

cmd_verify_and_open() {
  cmd_close
  if ! cmd_verify_probe; then
    cmd_close
    exit 1
  fi

  # Проверяем Geo-IP (штат/город, если заданы) и синхронизируем часовой пояс
  if ! sync_geo_and_timezone; then
    cmd_close
    exit 1
  fi

  # Ждём появления tun-claude (в root netns или уже в claude-vpn) и переносим в claude-vpn
  local i
  for i in 1 2 3 4 5 6; do
    if ip link show "$TUN_DEV" >/dev/null 2>&1 || ip -n "$NS" link show "$TUN_DEV" >/dev/null 2>&1; then
      break
    fi
    sleep 0.5
  done

  if ip link show "$TUN_DEV" >/dev/null 2>&1; then
    ip link set "$TUN_DEV" netns "$NS"
  fi
  ip -n "$NS" addr replace 172.19.0.1/30 dev "$TUN_DEV"
  ip -n "$NS" link set "$TUN_DEV" mtu 1400 up
  ip -n "$NS" route replace default dev "$TUN_DEV"
  rm -f "$ERR_RUNTIME_FILE" 2>/dev/null || true
  echo "[GATE OPEN] Интерфейс $TUN_DEV перенесён в netns $NS, маршрут default открыт"
}

cmd_verify_netns() {
  local trace
  if ! trace="$(ip netns exec "$NS" curl -4 -fsS --max-time 8 "$TRACE_URL" 2>/dev/null)"; then
    echo "[GATE FAIL] Нет доступа к $TRACE_URL изнутри netns $NS (VPN выключен или маршрут закрыт)" >&2
    return 1
  fi
  check_trace_output "$trace"
}

cmd_start_vpn() {
  local mode
  mode="$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)"
  rm -f "$ERR_RUNTIME_FILE" 2>/dev/null || true
  systemctl start claude-netns.service 2>/dev/null || true
  if [ "$mode" = "xray" ]; then
    echo "==> Запускаю / перезапускаю xray-claude.service..."
    if ! systemctl restart xray-claude.service; then
      echo "--- Причина ошибки xray-claude.service (journalctl) ---" >&2
      journalctl -u xray-claude.service -n 12 --no-pager -o cat >&2 || true
      print_vpn_diagnostics
      return 1
    fi
  fi
  echo "==> Запускаю / перезапускаю sing-box-claude.service..."
  if ! systemctl restart sing-box-claude.service; then
    echo "--- Причина ошибки sing-box-claude.service (journalctl) ---" >&2
    journalctl -u sing-box-claude.service -n 12 --no-pager -o cat >&2 || true
    print_vpn_diagnostics
    return 1
  fi
  cmd_status
}

exec_in_netns() {
  local user_home
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"

  # Берём актуальный часовой пояс, синхронизированный по IP
  local active_tz="$TIMEZONE"
  if [ -f "$TZ_RUNTIME_FILE" ]; then
    active_tz="$(cat "$TZ_RUNTIME_FILE")"
  elif [ "$active_tz" = "auto" ] || [ -z "$active_tz" ]; then
    active_tz="$(cat /etc/timezone 2>/dev/null || echo America/New_York)"
  fi

  # Сохраняем WSLg-переменные, чтобы окна открывались на рабочем столе Windows 11
  local disp="${DISPLAY:-:0}"
  local wdisp="${WAYLAND_DISPLAY:-wayland-0}"
  local pulse="${PULSE_SERVER:-unix:/mnt/wslg/PulseServer}"

  # Отдельный XDG_RUNTIME_DIR для обычного пользователя (чтобы не было Permission denied на /run/user/0/dconf)
  local user_uid xdg_rt
  user_uid="$(id -u "$WSL_USER")"
  xdg_rt="/run/user/${user_uid}"
  if [ ! -d "$xdg_rt" ]; then
    mkdir -p "$xdg_rt"
    chown "${WSL_USER}:${WSL_USER}" "$xdg_rt"
    chmod 700 "$xdg_rt"
  fi
  if [ -S "/mnt/wslg/runtime-dir/${wdisp}" ]; then
    ln -sfn "/mnt/wslg/runtime-dir/${wdisp}" "${xdg_rt}/${wdisp}"
  fi
  if [ -e "/mnt/wslg/runtime-dir/${wdisp}.lock" ]; then
    ln -sfn "/mnt/wslg/runtime-dir/${wdisp}.lock" "${xdg_rt}/${wdisp}.lock"
  fi

  # Если текущая папка недоступна пользователю (например /root при отключённом /mnt/c) — переходим в его HOME
  if [[ "$PWD" == "/root" || "$PWD" == /root/* ]] || ! sudo -u "$WSL_USER" test -r . -a -x . 2>/dev/null; then
    cd "$user_home" 2>/dev/null || cd /
  fi

  exec ip netns exec "$NS" sudo -u "$WSL_USER" env \
    -u DBUS_SESSION_BUS_ADDRESS \
    HOME="$user_home" \
    USER="$WSL_USER" \
    TZ="$active_tz" \
    LANG="$LOCALE" \
    LC_ALL="$LOCALE" \
    LANGUAGE="en_US:en" \
    DISPLAY="$disp" \
    WAYLAND_DISPLAY="$wdisp" \
    XDG_RUNTIME_DIR="$xdg_rt" \
    PULSE_SERVER="$pulse" \
    GUI_BACKEND="$GUI_BACKEND" \
    XCURSOR_THEME="Adwaita" \
    XCURSOR_SIZE="24" \
    BROWSER="/usr/local/bin/brave-en" \
    "$@"
}

ensure_default_keyring() {
  local user_home keyring_dir
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"
  keyring_dir="${user_home}/.local/share/keyrings"
  if [ ! -f "${keyring_dir}/Default_keyring.keyring" ]; then
    mkdir -p "$keyring_dir"
    cat > "${keyring_dir}/Default_keyring.keyring" << 'EOF'
[keyring]
display-name=Default keyring
ctime=0
mtime=0
lock-on-idle=false
lock-after=false
EOF
    printf 'Default_keyring' > "${keyring_dir}/default"
    chown -R "${WSL_USER}:${WSL_USER}" "${user_home}/.local"
    chmod 700 "$keyring_dir"
    chmod 600 "${keyring_dir}/Default_keyring.keyring" "${keyring_dir}/default"
  fi
}

cmd_desktop() {
  ensure_vpn_started
  cmd_verify_netns
  ensure_default_keyring
  local gui_flags=()
  if [ "${GUI_BACKEND,,}" = "wayland" ]; then
    gui_flags=(--ozone-platform=wayland --enable-features=WaylandWindowDecorations --disable-smooth-scrolling --log-level=3)
  else
    gui_flags=(--ozone-platform=x11 --disable-smooth-scrolling --log-level=3)
  fi
  echo "==> Запускаю Claude Desktop внутри $NS (графика: ${GUI_BACKEND})..."
  # --disable-smooth-scrolling убирает рывки поверх RDP-скролла WSLg;
  # gnome-keyring-daemon + gnome-libsecret сохраняет сессию входа без всплывающего окна пароля
  if command -v gnome-keyring-daemon >/dev/null 2>&1; then
    exec_in_netns dbus-run-session -- bash -c '
      eval "$(gnome-keyring-daemon --start --components=secrets 2>/dev/null || true)"
      exec claude-desktop --password-store=gnome-libsecret "$@"
    ' _ "${gui_flags[@]}"
  else
    exec_in_netns dbus-run-session -- claude-desktop --password-store=basic "${gui_flags[@]}"
  fi
}

cmd_brave() {
  ensure_vpn_started
  cmd_verify_netns
  local bin="/usr/local/bin/brave-en"
  [ -x "$bin" ] || bin="/usr/local/bin/opera-en"
  if [ $# -gt 0 ]; then
    echo "==> Запускаю Brave EN-US внутри $NS ($*)..."
  else
    echo "==> Запускаю Brave EN-US внутри $NS..."
  fi
  exec_in_netns "$bin" "$@"
}

cmd_opera() {
  cmd_brave "$@"
}

cmd_files() {
  ensure_vpn_started
  cmd_verify_netns
  local fm=""
  if [ -x /usr/bin/pcmanfm ]; then
    fm="/usr/bin/pcmanfm"
  elif [ -x /usr/local/bin/nautilus ]; then
    fm="/usr/local/bin/nautilus"
  else
    echo "[GATE FAIL] Файловый менеджер (pcmanfm) ещё не установлен — нажмите «Обновить среду Ubuntu»." >&2
    return 1
  fi
  local user_home target_dir
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"
  target_dir="${1:-$user_home}"
  echo "==> Запускаю Проводник (pcmanfm) внутри $NS (${target_dir})..."
  if command -v dbus-run-session >/dev/null 2>&1; then
    exec_in_netns dbus-run-session -- "$fm" "$target_dir"
  fi
  exec_in_netns "$fm" "$target_dir"
}

cmd_shell() {
  ensure_vpn_started
  cmd_verify_netns
  if [ -x /usr/bin/zsh ]; then
    exec_in_netns /usr/bin/zsh -l
  else
    exec_in_netns /bin/bash -l
  fi
}

cmd_run() {
  if [ $# -eq 0 ]; then
    echo "Использование: $0 run <команда...>" >&2
    exit 1
  fi
  ensure_vpn_started
  cmd_verify_netns
  exec_in_netns "$@"
}

cmd_status() {
  local mode xray_ver sb_state ok="1"
  mode="$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)"
  xray_ver="$(/usr/local/bin/xray version 2>/dev/null | head -n 1 | awk '{print $2}' || cat /etc/claude-guard/xray.version 2>/dev/null || echo unknown)"
  sb_state="$(get_service_state sing-box-claude.service)"
  echo "=== Сервисы (транспорт: $mode, xray: $xray_ver) ==="
  echo "  claude-netns:    $(get_service_state claude-netns.service)"
  if [ "$mode" = "xray" ]; then
    echo "  xray-claude:     $(get_service_state xray-claude.service)"
  fi
  echo "  sing-box-claude: ${sb_state}"
  echo "  claude-portfwd:  $(get_service_state claude-portfwd.service) (ports: ${FORWARD_PORTS:-none})"
  echo "  fs-access-mode:  ${FS_ACCESS_MODE} (mounts: $(wc -l < "$ACTIVE_MOUNTS_FILE" 2>/dev/null || echo 0))"
  if [ -s "$ACTIVE_MOUNTS_FILE" ]; then
    while IFS='|' read -r mp wp; do
      [ -n "$mp" ] && echo "    • ${wp}  ->  ${mp}"
    done < "$ACTIVE_MOUNTS_FILE"
  fi
  echo ""
  echo "=== Маршруты внутри netns $NS ==="
  ip -n "$NS" route show 2>/dev/null || echo "  (netns не создан)"
  echo ""
  echo "=== Проверка claude.ai/cdn-cgi/trace изнутри $NS ==="
  if trace="$(ip netns exec "$NS" curl -4 -fsS --max-time 8 "$TRACE_URL" 2>/dev/null)"; then
    printf '%s\n' "$trace" | grep -E '^(ip|loc|colo|tls|http)=' || true
    if check_trace_output "$trace"; then
      [ -f "$GEO_RUNTIME_FILE" ] && cat "$GEO_RUNTIME_FILE" || true
    else
      ok="0"
    fi
  else
    echo "  [НЕТ СЕТИ / ЗАБЛОКИРОВАНО]"
    ok="0"
  fi
  if [ "$sb_state" != "active" ] || [ "$ok" != "1" ]; then
    echo ""
    echo "=== Причина ошибки VPN ==="
    print_vpn_diagnostics
    ok="0"
  fi
  echo ""
  echo "=== Лог мини-ТСПУ ($LOG_FILE) ==="
  if [ -f "$LOG_FILE" ]; then
    echo "  Размер: $(du -h "$LOG_FILE" | cut -f1)"
    tail -n 15 "$LOG_FILE"
  else
    echo "  (лог ещё не создан)"
  fi
  [ "$ok" = "1" ]
}

cmd_reset_id() {
  local with_browser="0"
  if [ "${1:-}" = "--with-opera" ] || [ "${1:-}" = "--with-browser" ]; then
    with_browser="1"
  fi

  local user_home
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"

  echo "==> Останавливаю процессы Claude..."
  pkill -u "$WSL_USER" -f claude-desktop 2>/dev/null || true
  pkill -u "$WSL_USER" -x claude 2>/dev/null || true
  if [ "$with_browser" = "1" ]; then
    echo "==> Останавливаю Brave / браузер..."
    pkill -u "$WSL_USER" -f brave 2>/dev/null || true
    pkill -u "$WSL_USER" -x opera 2>/dev/null || true
  fi
  sleep 1

  echo "==> Удаляю данные Claude (.claude, .claude.json, ~/.config/Claude, связку ключей, кэш)..."
  pkill -u "$WSL_USER" -x gnome-keyring-daemon 2>/dev/null || true
  rm -rf \
    "${user_home}/.claude" \
    "${user_home}/.claude.json" \
    "${user_home}/.claude.json.backup" \
    "${user_home}/.config/Claude" \
    "${user_home}/.cache/Claude" \
    "${user_home}/.local/share/Claude" \
    "${user_home}/.local/share/keyrings"
  ensure_default_keyring

  if [ "$with_browser" = "1" ]; then
    echo "==> Удаляю профиль и куки Brave (~/.config/BraveSoftware, ~/.cache/BraveSoftware)..."
    rm -rf "${user_home}/.config/BraveSoftware" "${user_home}/.cache/BraveSoftware" \
           "${user_home}/.config/opera" "${user_home}/.cache/opera"
  fi

  local old_mid="(none)"
  [ -f /etc/machine-id ] && old_mid="$(cat /etc/machine-id)"

  echo "==> Перегенерирую /etc/machine-id и /var/lib/dbus/machine-id..."
  rm -f /etc/machine-id /var/lib/dbus/machine-id
  if command -v systemd-machine-id-setup >/dev/null 2>&1; then
    systemd-machine-id-setup
  else
    cat /proc/sys/kernel/random/uuid | tr -d '-' > /etc/machine-id
  fi
  mkdir -p /var/lib/dbus
  ln -sf /etc/machine-id /var/lib/dbus/machine-id

  local new_mid
  new_mid="$(cat /etc/machine-id)"
  echo ""
  echo "[RESET OK]"
  echo "  Старый machine-id: $old_mid"
  echo "  Новый  machine-id: $new_mid"
  echo "  Очищены: .claude, .claude.json*, ~/.config/Claude$([ "$with_browser" = "1" ] && echo ', ~/.config/BraveSoftware')"
  echo "  Совет: после сброса machine-id можно перезапустить WSL (wsl --terminate), чтобы D-Bus/systemd подхватили новый ID."
}

cmd_install_xray() {
  local req_ver="${1:-${XRAY_VERSION:-latest}}"
  local tag="$req_ver"
  if [ "$tag" != "latest" ] && [ -n "$tag" ]; then
    [[ "$tag" == v* ]] || tag="v${tag}"
  fi

  local url resolved_tag
  if [ "$tag" = "latest" ] || [ -z "$tag" ]; then
    echo "==> Загружаю последний релиз XTLS/Xray-core..."
    local rel_json
    rel_json="$(curl -fsSL https://api.github.com/repos/XTLS/Xray-core/releases/latest)"
    resolved_tag="$(printf '%s' "$rel_json" | jq -r '.tag_name // "latest"')"
    url="$(printf '%s' "$rel_json" | jq -r '.assets[].browser_download_url' | grep -E 'Xray-linux-64\.zip$' | head -n 1)"
  else
    echo "==> Загружаю Xray-core версии ${tag}..."
    resolved_tag="$tag"
    url="https://github.com/XTLS/Xray-core/releases/download/${tag}/Xray-linux-64.zip"
  fi

  if [ -z "$url" ]; then
    echo "[ERROR] Не найден архив Xray-linux-64.zip для версии ${tag}" >&2
    exit 1
  fi

  curl -fSL "$url" -o /tmp/xray.zip
  mkdir -p /usr/local/share/xray /etc/xray /etc/claude-guard
  rm -rf /tmp/xray-extract
  unzip -qo /tmp/xray.zip -d /tmp/xray-extract
  systemctl stop xray-claude.service 2>/dev/null || true
  install -m 755 /tmp/xray-extract/xray /usr/local/bin/xray
  [ -f /tmp/xray-extract/geoip.dat ] && cp /tmp/xray-extract/geoip.dat /usr/local/share/xray/
  [ -f /tmp/xray-extract/geosite.dat ] && cp /tmp/xray-extract/geosite.dat /usr/local/share/xray/
  echo "$resolved_tag" > /etc/claude-guard/xray.version
  rm -rf /tmp/xray.zip /tmp/xray-extract

  echo "==> Установлен: $(/usr/local/bin/xray version | head -n 1)"
  if [ "$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)" = "xray" ]; then
    systemctl restart xray-claude.service
    systemctl restart sing-box-claude.service
  fi
  cmd_status
}

is_safe_linux_mount_path() {
  local p="$1"
  [[ "$p" =~ ^/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$ ]] || return 1
  case "$p" in
    /|/bin|/boot|/dev|/etc|/home|/lib|/lib32|/lib64|/libx32|/lost+found|/media|/mnt|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/var)
      return 1 ;;
    /bin/*|/boot/*|/dev/*|/etc/*|/lib/*|/lib32/*|/lib64/*|/media/*|/mnt/*|/proc/*|/root/*|/run/*|/sbin/*|/sys/*|/usr/*|/var/*)
      return 1 ;;
  esac
  [[ "$p" == *"/.."* ]] && return 1
  return 0
}

cmd_apply_mounts() {
  local boot_mode="0"
  [ "${1:-}" = "--boot" ] && boot_mode="1"

  local want_auto="false"
  [ "${FS_ACCESS_MODE,,}" = "all" ] && want_auto="true"

  # Синхронизируем [automount] в /etc/wsl.conf и сообщаем GUI, если нужен перезапуск дистрибутива
  local cur_auto="true"
  if [ -f /etc/wsl.conf ] && grep -qiE '^\s*enabled\s*=\s*false' /etc/wsl.conf; then
    cur_auto="false"
  fi
  if [ "$boot_mode" = "0" ] && [ "$cur_auto" != "$want_auto" ]; then
    cat > /etc/wsl.conf << EOF
[boot]
systemd=true

[user]
default=${WSL_USER}

[interop]
appendWindowsPath=false

[automount]
enabled=${want_auto}
mountFsTab=false
EOF
    echo "[MOUNTS RESTART_NEEDED] /etc/wsl.conf обновлён: automount.enabled=${want_auto}"
  fi

  mkdir -p /var/lib/claude-guard
  local user_uid user_gid
  user_uid="$(id -u "$WSL_USER")"
  user_gid="$(id -g "$WSL_USER")"

  # Собираем желаемый список точек монтирования
  declare -A desired=()
  local order=()
  if [ -n "$TRUSTED_MOUNTS" ]; then
    IFS=';' read -ra pairs <<< "$TRUSTED_MOUNTS"
    for pair in "${pairs[@]}"; do
      pair="$(printf '%s' "$pair" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
      [ -z "$pair" ] && continue
      [[ "$pair" == *"=>"* ]] || continue
      local wp="${pair%%=>*}"
      local lp="${pair#*=>}"
      wp="$(printf '%s' "$wp" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
      lp="$(printf '%s' "$lp" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
      [ ${#lp} -gt 1 ] && lp="${lp%/}"
      if ! is_safe_linux_mount_path "$lp"; then
        echo "[MOUNTS WARN] Пропущена небезопасная точка монтирования: $lp" >&2
        continue
      fi
      desired["$lp"]="$wp"
      order+=("$lp")
    done
  fi

  # Размонтируем ранее смонтированные точки, которые убрали или переназначили
  if [ -f "$ACTIVE_MOUNTS_FILE" ]; then
    while IFS='|' read -r old_lp old_wp; do
      [ -z "$old_lp" ] && continue
      if [ -z "${desired[$old_lp]+x}" ] || [ "${desired[$old_lp]}" != "$old_wp" ]; then
        if mountpoint -q "$old_lp" 2>/dev/null; then
          umount -l "$old_lp" 2>/dev/null || true
          echo "[MOUNTS] Размонтировано: $old_lp"
        fi
      fi
    done < "$ACTIVE_MOUNTS_FILE"
  fi

  # Монтируем актуальные папки Windows (подпапки доступны автоматически)
  local new_state=""
  local mounted_cnt=0
  for lp in "${order[@]}"; do
    local wp="${desired[$lp]}"
    mkdir -p "$lp"
    chown "${user_uid}:${user_gid}" "$lp" 2>/dev/null || true
    if ! mountpoint -q "$lp" 2>/dev/null; then
      if mount -t drvfs "$wp" "$lp" -o "metadata,uid=${user_uid},gid=${user_gid},umask=022"; then
        echo "[MOUNTS] Смонтировано: ${wp} -> ${lp}"
      else
        echo "[MOUNTS FAIL] Не удалось смонтировать: ${wp} -> ${lp}" >&2
        continue
      fi
    else
      echo "[MOUNTS] Уже активно: ${wp} -> ${lp}"
    fi
    new_state+="${lp}|${wp}"$'\n'
    mounted_cnt=$((mounted_cnt + 1))
  done

  printf '%s' "$new_state" > "$ACTIVE_MOUNTS_FILE"
  echo "[MOUNTS OK] Режим=${FS_ACCESS_MODE}, активных папок=${mounted_cnt}"
}

case "${1:-}" in
  verify-probe)    cmd_verify_probe ;;
  verify-and-open) cmd_verify_and_open ;;
  close)           cmd_close ;;
  bypass-host-tun) cmd_bypass_host_tun ;;
  verify-netns)    cmd_verify_netns ;;
  desktop)         cmd_desktop ;;
  brave)           shift; cmd_brave "$@" ;;
  opera)           shift; cmd_opera "$@" ;;
  files)           shift; cmd_files "$@" ;;
  shell)           cmd_shell ;;
  run)             shift; cmd_run "$@" ;;
  status)          cmd_status ;;
  start-vpn)       cmd_start_vpn ;;
  install-xray)    shift; cmd_install_xray "${1:-}" ;;
  apply-mounts)    shift; cmd_apply_mounts "$@" ;;
  reset-id)        shift; cmd_reset_id "$@" ;;
  *)
    echo "Использование: $0 {verify-probe|verify-and-open|close|verify-netns|desktop|run <cmd>|status|install-xray [ver]|apply-mounts [--boot]|reset-id [--with-opera]}" >&2
    exit 1
    ;;
esac
