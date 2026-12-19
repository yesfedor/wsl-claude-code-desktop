# WSL Claude Guard (`ubuntu-claude`)

Коробочная изолированная среда для запуска **официального Claude Desktop / Claude Code** и **Brave Browser (EN-US + встроенный антифингерпринтинг Shields)** на Windows 11 через **WSL 3.x + WSLg** с железным killswitch, «мини-ТСПУ», родным **Xray-core** (с выбором версии ядра) и **нативным Windows 11 Fluent GUI (`pywebview` + системный трей + иконка в таскбаре)**.

> **Инструкция для пользователей (без тех. жаргона):** открыть онлайн → **[WSL Claude Guard Guide](https://fivgpn.pages.fivgpn.com/wsl-claude-code-desktop/)** *(или локально [readme.html](readme.html))*.

## Установка для обычных пользователей (без Git)

1. Нажмите зелёную кнопку **`<> Code` → `Download ZIP`** вверху страницы *(или скачайте напрямую: [wsl-claude-code-desktop.zip](https://github.com/yesfedor/wsl-claude-code-desktop/archive/refs/heads/main.zip))*.
2. Распакуйте архив в любую удобную папку на диске (например `C:\wsl-claude` или `D:\Programs\wsl-claude` — лучше без русских букв и пробелов в пути).
3. Откройте внутри папки **[readme.html](readme.html)** (понятная пошаговая инструкция) и один раз дважды кликните по **`build.bat`** — он сам соберёт приложение и создаст ярлык **`WSL Claude Guard`**.
4. Дальше просто запускайте ярлык **`WSL Claude Guard`** (подробные 4 шага первой настройки — в [онлайн-инструкции](https://fivgpn.pages.fivgpn.com/wsl-claude-code-desktop/)).

---

## Структура проекта

```text
wsl-claude/
├── build.bat              # Собрать dist\wsl-claude-guard.exe + создать ярлык в корне (+ Рабочий стол)
├── readme.html            # Короткая инструкция для пользователей (без тех. жаргона)
├── WSL Claude Guard.lnk   # Появляется автоматически после build.bat (в .gitignore)
├── .env.example           # Шаблон конфигурации (.env создаётся автоматически и скрыт в .gitignore)
└── src/                   # Все исходники, скрипты и ресурсы
    ├── setup.py           # Нативный Windows 11 GUI + системный трей (pywebview + pystray)
    ├── ui/                # Модульный интерфейс Win11 Dark Fluent (Vue 3 runtime, CSS, компоненты)
    ├── run-dev.bat        # Dev-запуск src\setup.py напрямую без сборки .exe
    ├── assets/            # Фирменная иконка 512×512 (app.ico / app.png)
    ├── build-exe.ps1      # Сборка --onefile --noconsole .exe и создание ярлыков
    ├── install.ps1        # Импорт и настройка WSL-дистрибутива
    ├── start-claude.ps1   # Запуск Claude Desktop через WSLg
    ├── status.ps1         # Проверка сервисов, trace и лога мини-ТСПУ
    ├── create-shortcuts.ps1
    └── scripts/           # Linux-скрипты (provision.sh, render-singbox.py, claude-gate.sh)
```

## Обновление без перекачки ZIP

В окне программы вверху справа есть кнопка **«Проверить обновления»** (стрелка «↓»; при наличии новой версии на ней зажигается точка). Она скачивает `main.zip` с GitHub, сравнивает файлы `src/`, `build.bat`, `readme.html`, `README.md`, `.env.example` с локальными, заменяет только изменённые, синхронизирует `claude-gate.sh` / `render-singbox.py` внутрь Ubuntu и пересобирает `.exe` (`src\update-rebuild.ps1`). **`.env`, `dist\`, `lnk\` и виртуальный диск WSL никогда не трогаются.** Если изменился `provision.sh`, программа подскажет нажать «Обновить».

## Требования к ПК (автопроверка встроена в GUI)

При старте приложение само проверяет готовность Windows (индикатор **«ПК: готов / проблемы»** вверху окна) и умеет починить всё одной кнопкой **«Исправить (Админ)»** (`src\fix-wsl-prereqs.ps1`):

- **Windows 11** (сборка 22000+ для нативных окон Claude Desktop и Brave через WSLg) и 12–15 ГБ свободного места.
- **Аппаратная виртуализация в BIOS/UEFI**: **Intel VT-x** (*Virtualization Technology*) или **AMD-V / SVM Mode** (включается в BIOS).
- **Платформа виртуальной машины (`VirtualMachinePlatform`) + `Microsoft-Windows-Subsystem-Linux` + гипервизор (`bcdedit /set hypervisorlaunchtype auto`)** — работает и на **Windows 11 Home**, полноценный Hyper-V Manager не обязателен.
- **WSL 2.x / 3.x + WSLg** (`wsl --update`, служба `WSLService` не отключена).

## Быстрый старт (Windows 11)

1. Убедитесь, что WSL обновлён (`wsl --update`, рекомендуется **WSL 3.x**).
2. Запустите **`build.bat`** — соберёт автономный `dist\wsl-claude-guard.exe` без консоли, создаст ярлык **`WSL Claude Guard.lnk`** прямо в корне папки и предложит добавить его на Рабочий стол *(для разработки без сборки `.exe` есть `src\run-dev.bat`)*.
3. В окне **WSL Claude Guard**:
   - Нажмите **VPN** — вставьте ссылку `vless://...` / `hysteria2://...`, нажмите **Разобрать URI**, задайте `EXPECTED_IP` / `EXPECTED_LOC` с `https://claude.ai/cdn-cgi/trace` и при необходимости выберите нужную версию ядра **Xray-core** из списка релизов.
   - На строке **Образ Ubuntu** нажмите **Обзор…** или **Скачать 24.04**.
   - Нажмите **Установить** — прогресс-бар вверху проведёт по 4 шагам до зелёного уведомления **«Установка завершена»**. После установки кнопка сменится на **Обновить**, а главной станет **Claude Desktop**.
   - Блок **«Параметры и настройки»** сворачивается в 1 клик, отдавая всё место под журнал операций. Внутри также находятся Win11-тумблеры **В трей при закрытии**, **Запускать свёрнутым** и **Автозапуск с Windows 11**.

---

## Параметры `.env`

| Параметр | Что значит |
|---|---|
| `WSL_DISTRO` | Имя изолированной Linux-системы в `wsl -l -v` (например `ubuntu-claude`). |
| `WSL_DIR` | Папка на диске Windows для `ext4.vhdx` (лучше SSD 15+ ГБ). |
| `WSL_IMAGE` | Установочный образ Ubuntu (`.wsl` или `.rootfs.tar.gz`). |
| `WSL_USER` | Обычный Linux-пользователь (не `root` — нужен для песочницы Brave и Claude; `sudo` без пароля, группы `video,render` для аппаратного GPU). |
| `VPN_URI` | Ссылка `vless://...` (Reality / Vision / xHTTP / gRPC / WS / TCP) или `hysteria2://...` из `v2rayN`. |
| `VPN_SERVER_IP` | **Входной** IPv4 вашего VPN-сервера (куда подключается Xray/sing-box, `ipv4_only`). |
| `XRAY_VERSION` | Версия ядра VLESS `XTLS/Xray-core` (`latest` или конкретный тег, например `v25.10.15`). |
| `EXPECTED_IP` / `EXPECTED_LOC` / `EXPECTED_REGION` / `EXPECTED_CITY` / `EXPECTED_COLO` | Ожидаемый **выходной** IP, страна, штат/регион, город и узел Cloudflare (Geo-данные автозаполняются по IP кнопкой «Определить Geo»). |
| `DNS_SERVER` | DNS внутри VPN (по умолчанию Google DoH по IP `https://8.8.8.8/dns-query`, также DoT `tls://8.8.8.8:853`). |
| `TIMEZONE` | `auto` — при каждом старте VPN синхронизирует часовой пояс ОС и Brave по реальному IP (`ipinfo.io/json`). |
| `TRAFFIC_MODE` | `all_vpn` (блок IPv6, STUN/WebRTC и `.ru`/`.рф`/`.su`/`.by`, остальное строго через VPN) или `strict` (только белый список доменов). |
| `LOG_MAX_MB` | Жёсткий потолок размера лога аудита `/var/log/claude-guard/sing-box.log` (по умолчанию `10` МБ). |
| `INSTALL_CLAUDE_CLI` | `1` — ставить дополнительно консольный `claude` CLI (с симлинком `/usr/local/bin/claude`). |
| `FORWARD_PORTS` | Локальные dev-порты для проброса на Windows `localhost` через `socat` (`3000,5173,8000,8080` или `winPort:wslPort`). |
| `FS_ACCESS_MODE` | Доступ к дискам Windows: `trusted` (**по умолчанию** — `/mnt/c` отключён в `/etc/wsl.conf`, видны только разрешённые папки) или `all` (все диски Windows). |
| `TRUSTED_MOUNTS` | Список папок Windows → Ubuntu в формате `C:\dev\projects=>/projects;D:\work=>/work` (настраивается в `⋯ Ещё → Папки Windows` с валидатором). |
| `GUI_BACKEND` | Бэкенд окон WSLg: `x11` (по умолчанию — стабильно для Brave и Claude + аппаратный GPU `video,render`) или `wayland`. Частота монитора (>60 Гц) автоматически прописывается в `%USERPROFILE%\.wslgconfig`. |
| `TRAY_ON_CLOSE` / `START_MINIMIZED` | `1`/`0` — сворачивать в трей по `×` и запускать свёрнутым. |

---

## Как устроена защита

1. **Изолированный network namespace `claude-vpn`**:
   - Внутри `claude-vpn` физически нет `eth0` — только `lo` и `tun-claude`. Остальные ваши WSL-дистрибутивы (`ubuntu-26.04-dev`, `docker-desktop` и др.) вообще не задеты.
   - Упал туннель → пропал `tun-claude` → 0 маршрутов наружу (утечка РФ-IP физически невозможна).
2. **Родной `Xray-core` + `sing-box` TUN**:
   - Для `vless://` транспорт держит нативный **Xray-core** выбранной версии (`XRAY_VERSION`: от `v1.8.x` / `v25.x` до последних `v26+` с Reality, `xtls-rprx-vision`, `xHTTP`, `X25519MLKEM768`).
   - `sing-box` отвечает за `tun-claude` в `claude-vpn`, DoH/DoT DNS (`ipv4_only`) и L7-фильтрацию «мини-ТСПУ» (блок IPv6, STUN/WebRTC, `.ru`/`.рф`/`.su`/`.by`).
   - В WSL mirrored-режиме `bypass-host-tun` автоматически прописывает прямой маршрут до входного IPv4 сервера через физический шлюз (`eth0`) мимо TUN-адаптера `v2rayN`.
3. **Событийная блокировка (`event-driven gate`)**:
   - `tun-claude` поднимается с `auto_route: false`.
   - В `ExecStartPost` скрипт `claude-gate.sh` проверяет `https://claude.ai/cdn-cgi/trace` через локальный SOCKS5 (`127.0.0.1:10899`) и **только при 100% совпадении `ip`/`loc`/`colo`** переносит `tun-claude` в `claude-vpn` и открывает маршрут `default`. При любом обрыве маршрут сразу закрывается.
4. **Безопасный проброс dev-портов (`claude-portfwd.service`)**:
   - `socat` пробрасывает только указанные `127.0.0.1:<port>` в `claude-vpn` без добавления IP-маршрутов — killswitch остаётся нетронутым.
5. **Изоляция файловой системы Windows (`trusted` по умолчанию)**:
   - В `/etc/wsl.conf` по умолчанию выставляется `[automount] enabled = false` — диски `/mnt/c`, `/mnt/d` физически не смонтированы.
   - В окне **`⋯ Ещё → Папки Windows`** можно плюсиком добавить только доверенные папки с короткими путями в Ubuntu (например `C:\dev\projects` → `/projects`); все подпапки доступны автоматически, а подняться выше папки в Windows невозможно. Валидатор блокирует системные пути Windows/Linux и перекрытия. При желании в том же окне можно переключиться на **«Вся ФС Windows»**.
   - Для `xdg-open .` и открытия папок установлен лёгкий файловый менеджер `pcmanfm`.
6. **Чистое окружение без утечек Windows**:
   - `appendWindowsPath=false` в `/etc/wsl.conf` — Windows-браузер случайно не откроется при OAuth-логине.
   - Внутри стоит **Brave Browser (`en-US`)** с аппаратным GPU (`d3d12_dri`), нативной защитой от фингерпринтинга **Brave Shields (Farbling)** для WebGL/WebGPU/Canvas/Audio, реальными Enterprise-политиками `/etc/brave/policies/managed/claude-guard.json` (`WebRtcIPHandling: disable_non_proxied_udp`, отключены Rewards/Wallet/VPN/Leo/News/Tor и телеметрия) и без серой рамки Weston.
   - Таймер `claude-log-trim.timer` держит лог строго в пределах `LOG_MAX_MB` МБ.

---

## Скрипты PowerShell (для запуска без GUI)

```powershell
.\src\install.ps1          # импорт и настройка дистрибутива (повторный запуск обновляет конфиг)
.\src\status.ps1           # статус сервисов, живой claude.ai/cdn-cgi/trace и лог мини-ТСПУ
.\src\start-claude.ps1     # проверка шлюза и запуск Claude Desktop через WSLg
.\src\create-shortcuts.ps1 # создать ярлыки в lnk\ (флаг -AlsoDesktop — ещё и на Рабочий стол)
.\src\build-exe.ps1        # собрать dist\wsl-claude-guard.exe + ярлык в корне
```
