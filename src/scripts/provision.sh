#!/usr/bin/env bash
# Первичная настройка дистрибутива WSL (ubuntu-claude):
#   - пользователь ubuntu с passwordless sudo + /etc/wsl.conf (systemd=true, appendWindowsPath=false)
#   - таймзона America/New_York, локаль en_US.UTF-8 (без ru_RU), отключение IPv6
#   - sing-box + изолированный netns claude-vpn + event-driven gate
#   - ротация лога мини-ТСПУ (строгий лимит LOG_MAX_MB, по умолчанию 10 МБ)
#   - Google Chrome (для OAuth внутри claude-vpn) + официальный Claude Desktop (.deb) + опционально Claude CLI

set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

ENV_FILE="/etc/claude-guard/config.env"
if [ ! -f "$ENV_FILE" ]; then
  echo "Не найден $ENV_FILE" >&2
  exit 1
fi

# Безопасный парсер .env (не падает на '&', '#', '\' в VPN_URI и путях Windows!)
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"
  case "$line" in ''|'#'*) continue ;; esac
  if [[ "$line" == *=* ]]; then
    key="${line%%=*}"
    val="${line#*=}"
    key="$(printf '%s' "$key" | tr -d '[:space:]')"
    val="${val#\"}" ; val="${val%\"}"
    val="${val#\'}" ; val="${val%\'}"
    [ -n "$key" ] && export "${key}=${val}"
  fi
done < "$ENV_FILE"

WSL_USER="${WSL_USER:-ubuntu}"
TIMEZONE="${TIMEZONE:-auto}"
LOCALE="${LOCALE:-en_US.UTF-8}"
LOG_MAX_MB="${LOG_MAX_MB:-10}"
INSTALL_CLAUDE_CLI="${INSTALL_CLAUDE_CLI:-1}"

# --- 1. Пользователь и /etc/wsl.conf ------------------------------------------
if ! id "$WSL_USER" >/dev/null 2>&1; then
  echo "==> Создаю пользователя $WSL_USER..."
  useradd -m -s /bin/bash -G sudo "$WSL_USER"
fi
echo "${WSL_USER} ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-${WSL_USER}-nopasswd"
chmod 440 "/etc/sudoers.d/90-${WSL_USER}-nopasswd"

cat > /etc/wsl.conf << EOF
[boot]
systemd=true

[user]
default=${WSL_USER}

[interop]
appendWindowsPath=false
EOF

# Иконка дистрибутива для WSL 2.4+ / 3.x (меню «Пуск» и Windows Terminal)
if [ -f /usr/lib/wsl/claude-guard.ico ]; then
  cat > /etc/wsl-distribution.conf << EOF
[oobe]
defaultName = ${WSL_DISTRO:-ubuntu-claude}

[shortcut]
enabled = true
icon = /usr/lib/wsl/claude-guard.ico
EOF
fi

# --- 2. Базовые пакеты, локаль en_US.UTF-8, таймзона, Zsh + OMZ, без IPv6 -----
echo "[STEP 2.1]"
echo "==> Ставлю базовые пакеты (git, wget, zsh, утилиты)..."
apt-get update -qq
apt-get install -y -qq \
  curl wget git zsh jq unzip socat ca-certificates gnupg iproute2 locales \
  python3 dbus-x11 gnome-keyring libsecret-1-0 xdg-utils xclip wl-clipboard fonts-noto fonts-noto-color-emoji

# Беспарольная связка ключей GNOME Keyring по умолчанию (чтобы Claude Desktop сохранял логин без всплывающих окон пароля)
USER_HOME="$(getent passwd "$WSL_USER" | cut -d: -f6)"
KEYRING_DIR="${USER_HOME}/.local/share/keyrings"
if [ ! -f "${KEYRING_DIR}/Default_keyring.keyring" ]; then
  mkdir -p "$KEYRING_DIR"
  cat > "${KEYRING_DIR}/Default_keyring.keyring" << 'EOF'
[keyring]
display-name=Default keyring
ctime=0
mtime=0
lock-on-idle=false
lock-after=false
EOF
  printf 'Default_keyring' > "${KEYRING_DIR}/default"
  chown -R "${WSL_USER}:${WSL_USER}" "${USER_HOME}/.local"
  chmod 700 "$KEYRING_DIR"
  chmod 600 "${KEYRING_DIR}/Default_keyring.keyring" "${KEYRING_DIR}/default"
fi

# Лёгкий Oh My Zsh без автообновлений и всплывающих вопросов
USER_HOME="$(getent passwd "$WSL_USER" | cut -d: -f6)"
if [ ! -d "${USER_HOME}/.oh-my-zsh" ]; then
  echo "==> Настраиваю Oh My Zsh (без автообновлений)..."
  sudo -u "$WSL_USER" git clone --depth=1 https://github.com/ohmyzsh/ohmyzsh.git "${USER_HOME}/.oh-my-zsh" >/dev/null 2>&1 || true
fi
if [ -d "${USER_HOME}/.oh-my-zsh" ]; then
  cat > "${USER_HOME}/.zshrc" << 'EOF'
# Oh My Zsh (автообновления отключены — никаких вопросов при запуске)
zstyle ':omz:update' mode disabled
DISABLE_AUTO_UPDATE="true"
DISABLE_UPDATE_PROMPT="true"

export ZSH="$HOME/.oh-my-zsh"
ZSH_THEME="robbyrussell"
plugins=(git)
[ -f "$ZSH/oh-my-zsh.sh" ] && source "$ZSH/oh-my-zsh.sh"

export PATH="$HOME/.local/bin:$PATH"
alias pbcopy='xclip -selection clipboard'
alias pbpaste='xclip -selection clipboard -o'
EOF
  chown "$WSL_USER:$WSL_USER" "${USER_HOME}/.zshrc"
  chsh -s /usr/bin/zsh "$WSL_USER" >/dev/null 2>&1 || true
fi

echo "==> Настраиваю базовую таймзону и локаль ($LOCALE)..."
INIT_TZ="$TIMEZONE"
if [ "$INIT_TZ" = "auto" ] || [ -z "$INIT_TZ" ]; then
  INIT_TZ="America/New_York"
fi
ln -snf "/usr/share/zoneinfo/${INIT_TZ}" /etc/localtime
echo "$INIT_TZ" > /etc/timezone

sed -i "s/^# *${LOCALE} UTF-8/${LOCALE} UTF-8/" /etc/locale.gen
locale-gen "$LOCALE"
printf 'LANG=%s\nLC_ALL=%s\n' "$LOCALE" "$LOCALE" > /etc/default/locale

# Отключаем IPv6 (устраняем основной канал утечек)
cat > /etc/sysctl.d/99-claude-no-ipv6.conf << 'EOF'
net.ipv6.conf.all.disable_ipv6=1
net.ipv6.conf.default.disable_ipv6=1
EOF

# Лимит системного journald = 10M
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/00-limits.conf << EOF
[Journal]
SystemMaxUse=${LOG_MAX_MB}M
RuntimeMaxUse=${LOG_MAX_MB}M
EOF

# --- 3. Установка Xray-core (родной VLESS/Reality/Vision/xHTTP) + sing-box ----
echo "[STEP 2.2]"
XRAY_VERSION="${XRAY_VERSION:-latest}"
XRAY_TAG="$XRAY_VERSION"
if [ "$XRAY_TAG" != "latest" ] && [ -n "$XRAY_TAG" ]; then
  [[ "$XRAY_TAG" == v* ]] || XRAY_TAG="v${XRAY_TAG}"
fi
INSTALLED_XRAY_VER="$(cat /etc/claude-guard/xray.version 2>/dev/null || true)"

if [ ! -x /usr/local/bin/xray ] || { [ "$XRAY_TAG" != "latest" ] && [ "$INSTALLED_XRAY_VER" != "$XRAY_TAG" ]; }; then
  if [ "$XRAY_TAG" = "latest" ] || [ -z "$XRAY_TAG" ]; then
    echo "==> Устанавливаю Xray-core (последний релиз XTLS/Xray-core)..."
    XRAY_REL_JSON="$(curl -fsSL https://api.github.com/repos/XTLS/Xray-core/releases/latest)"
    XRAY_RESOLVED_TAG="$(printf '%s' "$XRAY_REL_JSON" | jq -r '.tag_name // "latest"')"
    XRAY_URL="$(printf '%s' "$XRAY_REL_JSON" | jq -r '.assets[].browser_download_url' | grep -E 'Xray-linux-64\.zip$' | head -n 1)"
  else
    echo "==> Устанавливаю Xray-core версии ${XRAY_TAG}..."
    XRAY_RESOLVED_TAG="$XRAY_TAG"
    XRAY_URL="https://github.com/XTLS/Xray-core/releases/download/${XRAY_TAG}/Xray-linux-64.zip"
  fi
  if [ -z "$XRAY_URL" ]; then
    echo "Не удалось найти Xray-linux-64.zip для версии ${XRAY_TAG}" >&2
    exit 1
  fi
  curl -fSL "$XRAY_URL" -o /tmp/xray.zip
  mkdir -p /usr/local/share/xray /etc/xray /etc/claude-guard
  unzip -qo /tmp/xray.zip -d /tmp/xray-extract
  install -m 755 /tmp/xray-extract/xray /usr/local/bin/xray
  [ -f /tmp/xray-extract/geoip.dat ] && cp /tmp/xray-extract/geoip.dat /usr/local/share/xray/
  [ -f /tmp/xray-extract/geosite.dat ] && cp /tmp/xray-extract/geosite.dat /usr/local/share/xray/
  echo "$XRAY_RESOLVED_TAG" > /etc/claude-guard/xray.version
  rm -rf /tmp/xray.zip /tmp/xray-extract
  echo "==> Установлен Xray-core: ${XRAY_RESOLVED_TAG}"
fi

if ! command -v sing-box >/dev/null 2>&1; then
  echo "==> Устанавливаю sing-box..."
  SB_URL="$(curl -fsSL https://api.github.com/repos/SagerNet/sing-box/releases/latest \
    | jq -r '.assets[].browser_download_url' \
    | grep -E 'sing-box_.*_linux_amd64\.deb$' | head -n 1)"
  if [ -z "$SB_URL" ]; then
    echo "Не удалось найти .deb sing-box на GitHub" >&2
    exit 1
  fi
  curl -fSL "$SB_URL" -o /tmp/sing-box.deb
  apt-get install -y -qq /tmp/sing-box.deb
  rm -f /tmp/sing-box.deb
fi

# --- 4. Opera Worldwide (EN-US + защита WebRTC + блокировка геолокации) -------
echo "[STEP 2.3]"
if ! command -v opera >/dev/null 2>&1; then
  echo "==> Устанавливаю Opera (worldwide / deb.opera.com)..."
  curl -fsSL https://deb.opera.com/archive.key | gpg --dearmor --yes -o /usr/share/keyrings/opera-browser.gpg
  echo "deb [signed-by=/usr/share/keyrings/opera-browser.gpg] https://deb.opera.com/opera-stable/ stable non-free" \
    > /etc/apt/sources.list.d/opera-stable.list
  echo "opera-stable opera-stable/add-deb-source boolean true" | debconf-set-selections
  apt-get update -qq
  apt-get install -y -qq opera-stable
fi

# Политики Opera: защита от утечки WebRTC IP, блокировка браузерной геолокации, язык en-US
mkdir -p /etc/opera/policies/managed /etc/opt/chrome/policies/managed
cat > /etc/opera/policies/managed/claude-guard.json << 'EOF'
{
  "WebRtcIPHandling": "disable_non_proxied_udp",
  "DefaultGeolocationSetting": 2,
  "ApplicationLocaleValue": "en-US",
  "SpellCheckServiceEnabled": false
}
EOF

# Обёртка для запуска Opera строго на en-US, через X11 (в WSLg чинит скролл и общий буфер обмена с Windows 11)
cat > /usr/local/bin/opera-en << 'EOF'
#!/usr/bin/env bash
unset DBUS_SESSION_BUS_ADDRESS
OPERA_FLAGS=(--ozone-platform=x11 --lang=en-US --password-store=basic --enable-smooth-scrolling --log-level=3)
if command -v dbus-run-session >/dev/null 2>&1; then
  exec dbus-run-session -- /usr/bin/opera "${OPERA_FLAGS[@]}" "$@"
fi
exec /usr/bin/opera "${OPERA_FLAGS[@]}" "$@"
EOF
chmod +x /usr/local/bin/opera-en

# Делаем opera-en системным браузером по умолчанию (для OAuth-логина Claude Desktop)
update-alternatives --install /usr/bin/x-www-browser x-www-browser /usr/local/bin/opera-en 200
update-alternatives --set x-www-browser /usr/local/bin/opera-en 2>/dev/null || true

# --- 5. Официальный Claude Desktop (.deb от Anthropic) ------------------------
echo "[STEP 2.4]"
if ! dpkg -s claude-desktop >/dev/null 2>&1; then
  echo "==> Устанавливаю официальный Claude Desktop (.deb)..."
  CLAUDE_PKG_PATH="$(curl -fsSL "https://downloads.claude.ai/claude-desktop/apt/stable/dists/stable/main/binary-amd64/Packages" \
    | awk '/^Filename: pool\/main\/c\/claude-desktop\/claude-desktop_/ {print $2}' | sort -V | tail -n 1)"
  curl -fSL "https://downloads.claude.ai/claude-desktop/apt/stable/${CLAUDE_PKG_PATH}" -o /tmp/claude-desktop.deb
  apt-get install -y -qq /tmp/claude-desktop.deb
  rm -f /tmp/claude-desktop.deb
fi

# Опционально: Claude Code CLI
if [ "$INSTALL_CLAUDE_CLI" = "1" ] && ! command -v claude >/dev/null 2>&1; then
  echo "==> Устанавливаю Claude Code CLI..."
  sudo -u "$WSL_USER" bash -c "curl -fsSL https://claude.ai/install.sh | bash" || true
fi
USER_HOME="$(getent passwd "$WSL_USER" | cut -d: -f6)"
if [ -x "${USER_HOME}/.local/bin/claude" ]; then
  ln -sf "${USER_HOME}/.local/bin/claude" /usr/local/bin/claude
  grep -q '\.local/bin' "${USER_HOME}/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "${USER_HOME}/.bashrc"
  chown "$WSL_USER:$WSL_USER" "${USER_HOME}/.bashrc"
fi

# --- 6. Генерация конфига sing-box из .env ------------------------------------
echo "[STEP 2.5]"
mkdir -p /var/log/claude-guard /etc/sing-box /etc/netns/claude-vpn
# Любой IP в resolv.conf перехватывается hijack-dns внутри tun-claude и уходит в DoH/DoT sing-box
printf 'nameserver 8.8.8.8\n' > /etc/netns/claude-vpn/resolv.conf

python3 /usr/local/bin/render-singbox.py "$ENV_FILE" /etc/sing-box/config.json

# --- 7. Systemd-юниты: claude-netns + sing-box-claude + ротация лога 10 МБ ----
cat > /etc/systemd/system/claude-netns.service << 'EOF'
[Unit]
Description=Isolated Network Namespace for Claude (no eth0, killswitch by design)
Before=sing-box-claude.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash -c 'ip netns list | grep -qw claude-vpn || ip netns add claude-vpn; ip -n claude-vpn link set lo up; ip netns exec claude-vpn sysctl -w net.ipv6.conf.all.disable_ipv6=1 net.ipv6.conf.default.disable_ipv6=1 >/dev/null'
ExecStop=/bin/bash -c 'ip netns del claude-vpn 2>/dev/null || true'

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/xray-claude.service << 'EOF'
[Unit]
Description=Native Xray-core VLESS/Reality transport for claude-vpn (SOCKS5 127.0.0.1:10899)
After=network-online.target
Wants=network-online.target
ConditionPathExists=/etc/xray/config.json

[Service]
Type=simple
Environment=XRAY_LOCATION_ASSET=/usr/local/share/xray
ExecStartPre=/usr/local/bin/claude-gate.sh bypass-host-tun
ExecStart=/usr/local/bin/xray run -c /etc/xray/config.json
Restart=on-failure
RestartSec=3
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/sing-box-claude.service << 'EOF'
[Unit]
Description=sing-box TUN + Mini-TSPU for claude-vpn netns (event-driven IP gate)
After=network-online.target claude-netns.service xray-claude.service
Requires=claude-netns.service
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/usr/local/bin/claude-gate.sh close
ExecStartPre=/usr/local/bin/claude-gate.sh bypass-host-tun
ExecStart=/usr/bin/sing-box run -c /etc/sing-box/config.json
ExecStartPost=/usr/local/bin/claude-gate.sh verify-and-open
ExecStopPost=/usr/local/bin/claude-gate.sh close
Restart=on-failure
RestartSec=5
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF

# Жёсткий контроль размера лога мини-ТСПУ (не больше LOG_MAX_MB МБ)
cat > /usr/local/bin/claude-log-trim.sh << EOF
#!/usr/bin/env bash
LOG="/var/log/claude-guard/sing-box.log"
MAX_BYTES=\$(( ${LOG_MAX_MB} * 1024 * 1024 ))
KEEP_BYTES=\$(( MAX_BYTES / 2 ))
if [ -f "\$LOG" ]; then
  SIZE=\$(stat -c%s "\$LOG" 2>/dev/null || echo 0)
  if [ "\$SIZE" -gt "\$MAX_BYTES" ]; then
    tail -c "\$KEEP_BYTES" "\$LOG" > "\${LOG}.tmp" && cat "\${LOG}.tmp" > "\$LOG" && rm -f "\${LOG}.tmp"
  fi
fi
EOF
chmod +x /usr/local/bin/claude-log-trim.sh

cat > /etc/systemd/system/claude-log-trim.service << 'EOF'
[Unit]
Description=Trim Claude Guard sing-box log to 10MB max

[Service]
Type=oneshot
ExecStart=/usr/local/bin/claude-log-trim.sh
EOF

cat > /etc/systemd/system/claude-log-trim.timer << 'EOF'
[Unit]
Description=Check Claude Guard log size every 2 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
EOF

# Проброс локальных dev-портов из claude-vpn в Windows localhost (через socat, не ломая killswitch)
cat > /usr/local/bin/claude-portfwd.sh << 'EOF'
#!/usr/bin/env bash
set -euo pipefail
ENV_FILE="/etc/claude-guard/config.env"
if [ -f "$ENV_FILE" ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    if [[ "$line" == *=* ]]; then
      key="${line%%=*}"; val="${line#*=}"
      key="$(printf '%s' "$key" | tr -d '[:space:]')"
      val="${val#\"}" ; val="${val%\"}" ; val="${val#\'}" ; val="${val%\'}"
      [ -n "$key" ] && export "${key}=${val}"
    fi
  done < "$ENV_FILE"
fi
PORTS="${FORWARD_PORTS:-}"
if [ -z "$PORTS" ]; then
  echo "[PORTFWD] FORWARD_PORTS пуст — ничего не пробрасываю."
  sleep infinity
fi

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do
    kill "$p" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

IFS=',' read -ra ITEMS <<< "$PORTS"
for item in "${ITEMS[@]}"; do
  item="$(echo "$item" | tr -d '[:space:]')"
  [ -z "$item" ] && continue
  if [[ "$item" == *:* ]]; then
    WIN_PORT="${item%%:*}"
    NS_PORT="${item##*:}"
  else
    WIN_PORT="$item"
    NS_PORT="$item"
  fi
  echo "[PORTFWD] 127.0.0.1:${WIN_PORT} (Windows) -> claude-vpn 127.0.0.1:${NS_PORT}"
  socat "TCP-LISTEN:${WIN_PORT},bind=127.0.0.1,reuseaddr,fork" \
    "EXEC:ip netns exec claude-vpn socat STDIO TCP4\:127.0.0.1\:${NS_PORT}" &
  PIDS+=($!)
done
wait
EOF
chmod +x /usr/local/bin/claude-portfwd.sh

cat > /etc/systemd/system/claude-portfwd.service << 'EOF'
[Unit]
Description=Safe localhost port forwarder (Windows -> claude-vpn netns)
After=claude-netns.service
Requires=claude-netns.service

[Service]
Type=simple
ExecStart=/usr/local/bin/claude-portfwd.sh
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# Отключаем дефолтный sing-box.service, чтобы не конфликтовал с sing-box-claude.service
systemctl disable sing-box.service 2>/dev/null || true

# Очистка кэша apt (экономит ~300-400 МБ на ext4.vhdx)
apt-get autoremove -y -qq >/dev/null 2>&1 || true
apt-get clean >/dev/null 2>&1 || true
if [ "$(cat /etc/claude-guard/transport.mode 2>/dev/null || echo xray)" = "xray" ]; then
  systemctl enable xray-claude.service 2>/dev/null || true
else
  systemctl disable xray-claude.service 2>/dev/null || true
fi
systemctl enable claude-netns.service sing-box-claude.service claude-portfwd.service claude-log-trim.timer 2>/dev/null || true

echo ""
echo "=================================================================="
echo "Provision внутри WSL завершён!"
echo "Сейчас install.ps1 перезапустит дистрибутив для активации systemd."
echo "=================================================================="
