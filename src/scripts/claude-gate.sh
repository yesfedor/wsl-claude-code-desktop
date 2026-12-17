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
EXPECTED_COLO="${EXPECTED_COLO:-}"
TIMEZONE="${TIMEZONE:-auto}"
LOCALE="${LOCALE:-en_US.UTF-8}"
TZ_RUNTIME_FILE="/run/claude-guard.tz"

sync_timezone_from_ip() {
  local target_tz="$TIMEZONE"
  if [ "$target_tz" = "auto" ] || [ -z "$target_tz" ]; then
    local detected=""
    detected="$(curl -4 -fsS --max-time 6 --proxy "$PROBE_SOCKS" https://ipinfo.io/timezone 2>/dev/null | tr -d '\r\n' || true)"
    if [ -z "$detected" ] || [ ! -f "/usr/share/zoneinfo/${detected}" ]; then
      detected="$(curl -4 -fsS --max-time 6 --proxy "$PROBE_SOCKS" https://ipapi.co/timezone 2>/dev/null | tr -d '\r\n' || true)"
    fi
    if [ -n "$detected" ] && [ -f "/usr/share/zoneinfo/${detected}" ]; then
      target_tz="$detected"
    else
      target_tz="America/New_York"
      echo "[GATE WARN] Не удалось определить TZ по IP, использую fallback: $target_tz" >&2
    fi
  fi

  if [ -f "/usr/share/zoneinfo/${target_tz}" ]; then
    ln -snf "/usr/share/zoneinfo/${target_tz}" /etc/localtime
    echo "$target_tz" > /etc/timezone
    echo "$target_tz" > "$TZ_RUNTIME_FILE"
    echo "[GATE TZ] Часовой пояс синхронизирован по IP: $target_tz"
  fi
}

check_trace_output() {
  local trace="$1"
  local got_ip got_loc got_colo
  got_ip="$(printf '%s\n' "$trace" | awk -F= '$1=="ip"{print $2}')"
  got_loc="$(printf '%s\n' "$trace" | awk -F= '$1=="loc"{print $2}')"
  got_colo="$(printf '%s\n' "$trace" | awk -F= '$1=="colo"{print $2}')"

  if [ -z "$got_ip" ] || [ -z "$got_loc" ]; then
    echo "[GATE FAIL] Пустой или некорректный ответ от $TRACE_URL" >&2
    return 1
  fi

  if [ -n "$EXPECTED_IP" ] && [ "$got_ip" != "$EXPECTED_IP" ]; then
    echo "[GATE FAIL] IP не совпадает! Ожидали: $EXPECTED_IP, получили: $got_ip (loc=$got_loc, colo=$got_colo)" >&2
    return 1
  fi

  if [ -n "$EXPECTED_LOC" ] && [ "$got_loc" != "$EXPECTED_LOC" ]; then
    echo "[GATE FAIL] LOC не совпадает! Ожидали: $EXPECTED_LOC, получили: $got_loc (ip=$got_ip, colo=$got_colo)" >&2
    return 1
  fi

  if [ -n "$EXPECTED_COLO" ] && [ "$got_colo" != "$EXPECTED_COLO" ]; then
    echo "[GATE FAIL] COLO не совпадает! Ожидали: $EXPECTED_COLO, получили: $got_colo (ip=$got_ip, loc=$got_loc)" >&2
    return 1
  fi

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
      systemctl start xray-claude.service
    fi
  fi
  if ! systemctl is-active --quiet sing-box-claude.service; then
    echo "==> Запускаю sing-box-claude.service..."
    systemctl start sing-box-claude.service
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
  echo "[GATE FAIL] Не удалось получить ответ от $TRACE_URL через $PROBE_SOCKS" >&2
  return 1
}

cmd_verify_and_open() {
  cmd_close
  if ! cmd_verify_probe; then
    cmd_close
    exit 1
  fi

  # Автоматически подстраиваем часовой пояс системы под реальный IP VPN
  sync_timezone_from_ip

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
  if [ -S "/mnt/wslg/runtime-dir/${wdisp}" ] && [ ! -e "${xdg_rt}/${wdisp}" ]; then
    ln -sf "/mnt/wslg/runtime-dir/${wdisp}" "${xdg_rt}/${wdisp}"
  fi

  exec ip netns exec "$NS" sudo -u "$WSL_USER" env \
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
    BROWSER="/usr/local/bin/opera-en" \
    "$@"
}

spawn_detached_in_netns() {
  local log_file="$1"
  shift
  local user_home user_uid xdg_rt active_tz disp wdisp pulse
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"
  active_tz="$TIMEZONE"
  if [ -f "$TZ_RUNTIME_FILE" ]; then
    active_tz="$(cat "$TZ_RUNTIME_FILE")"
  elif [ "$active_tz" = "auto" ] || [ -z "$active_tz" ]; then
    active_tz="$(cat /etc/timezone 2>/dev/null || echo America/New_York)"
  fi
  disp="${DISPLAY:-:0}"
  wdisp="${WAYLAND_DISPLAY:-wayland-0}"
  pulse="${PULSE_SERVER:-unix:/mnt/wslg/PulseServer}"
  user_uid="$(id -u "$WSL_USER")"
  xdg_rt="/run/user/${user_uid}"
  if [ ! -d "$xdg_rt" ]; then
    mkdir -p "$xdg_rt"
    chown "${WSL_USER}:${WSL_USER}" "$xdg_rt"
    chmod 700 "$xdg_rt"
  fi
  if [ -S "/mnt/wslg/runtime-dir/${wdisp}" ] && [ ! -e "${xdg_rt}/${wdisp}" ]; then
    ln -sf "/mnt/wslg/runtime-dir/${wdisp}" "${xdg_rt}/${wdisp}"
  fi

  nohup ip netns exec "$NS" sudo -u "$WSL_USER" env \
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
    BROWSER="/usr/local/bin/opera-en" \
    "$@" </dev/null >"$log_file" 2>&1 &
  sleep 0.6
}

cmd_desktop() {
  ensure_vpn_started
  cmd_verify_netns
  echo "==> Запускаю Claude Desktop внутри $NS (фоновый запуск, окно откроется через 2-3 сек)..."
  spawn_detached_in_netns /tmp/claude-desktop.log dbus-run-session -- claude-desktop --password-store=basic
}

cmd_opera() {
  ensure_vpn_started
  cmd_verify_netns
  echo "==> Запускаю Opera EN-US внутри $NS (фоновый запуск, окно откроется через 2-3 сек)..."
  spawn_detached_in_netns /tmp/opera-en.log /usr/local/bin/opera-en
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
  local mode xray_ver
  mode="$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)"
  xray_ver="$(/usr/local/bin/xray version 2>/dev/null | head -n 1 | awk '{print $2}' || cat /etc/claude-guard/xray.version 2>/dev/null || echo unknown)"
  echo "=== Сервисы (транспорт: $mode, xray: $xray_ver) ==="
  echo "  claude-netns:    $(systemctl is-active claude-netns.service 2>/dev/null || echo inactive)"
  if [ "$mode" = "xray" ]; then
    echo "  xray-claude:     $(systemctl is-active xray-claude.service 2>/dev/null || echo inactive)"
  fi
  echo "  sing-box-claude: $(systemctl is-active sing-box-claude.service 2>/dev/null || echo inactive)"
  echo "  claude-portfwd:  $(systemctl is-active claude-portfwd.service 2>/dev/null || echo inactive) (ports: ${FORWARD_PORTS:-none})"
  echo ""
  echo "=== Маршруты внутри netns $NS ==="
  ip -n "$NS" route show 2>/dev/null || echo "  (netns не создан)"
  echo ""
  echo "=== Проверка claude.ai/cdn-cgi/trace изнутри $NS ==="
  if trace="$(ip netns exec "$NS" curl -4 -fsS --max-time 8 "$TRACE_URL" 2>/dev/null)"; then
    printf '%s\n' "$trace" | grep -E '^(ip|loc|colo|tls|http)=' || true
    check_trace_output "$trace" || true
  else
    echo "  [НЕТ СЕТИ / ЗАБЛОКИРОВАНО]"
  fi
  echo ""
  echo "=== Лог мини-ТСПУ ($LOG_FILE) ==="
  if [ -f "$LOG_FILE" ]; then
    echo "  Размер: $(du -h "$LOG_FILE" | cut -f1)"
    tail -n 25 "$LOG_FILE"
  else
    echo "  (лог ещё не создан)"
  fi
}

cmd_reset_id() {
  local with_opera="0"
  if [ "${1:-}" = "--with-opera" ]; then
    with_opera="1"
  fi

  local user_home
  user_home="$(getent passwd "$WSL_USER" | cut -d: -f6)"

  echo "==> Останавливаю процессы Claude..."
  pkill -u "$WSL_USER" -f claude-desktop 2>/dev/null || true
  pkill -u "$WSL_USER" -x claude 2>/dev/null || true
  if [ "$with_opera" = "1" ]; then
    echo "==> Останавливаю Opera..."
    pkill -u "$WSL_USER" -x opera 2>/dev/null || true
  fi
  sleep 1

  echo "==> Удаляю данные Claude (.claude, .claude.json, ~/.config/Claude, кэш)..."
  rm -rf \
    "${user_home}/.claude" \
    "${user_home}/.claude.json" \
    "${user_home}/.claude.json.backup" \
    "${user_home}/.config/Claude" \
    "${user_home}/.cache/Claude" \
    "${user_home}/.local/share/Claude"

  if [ "$with_opera" = "1" ]; then
    echo "==> Удаляю профиль и куки Opera (~/.config/opera, ~/.cache/opera)..."
    rm -rf "${user_home}/.config/opera" "${user_home}/.cache/opera"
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
  echo "  Очищены: .claude, .claude.json*, ~/.config/Claude$([ "$with_opera" = "1" ] && echo ', ~/.config/opera')"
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

case "${1:-}" in
  verify-probe)    cmd_verify_probe ;;
  verify-and-open) cmd_verify_and_open ;;
  close)           cmd_close ;;
  bypass-host-tun) cmd_bypass_host_tun ;;
  verify-netns)    cmd_verify_netns ;;
  desktop)         cmd_desktop ;;
  opera)           cmd_opera ;;
  shell)           cmd_shell ;;
  run)             shift; cmd_run "$@" ;;
  status)          cmd_status ;;
  install-xray)    shift; cmd_install_xray "${1:-}" ;;
  reset-id)        shift; cmd_reset_id "$@" ;;
  *)
    echo "Использование: $0 {verify-probe|verify-and-open|close|verify-netns|desktop|run <cmd>|status|install-xray [ver]|reset-id [--with-opera]}" >&2
    exit 1
    ;;
esac
