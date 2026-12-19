#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "pywebview>=5.3",
#   "pystray>=0.19.5",
#   "pillow>=10.4",
# ]
# ///
"""
WSL Claude Guard — нативное Windows 11 GUI-приложение (pywebview + системный трей + иконка в таскбаре).
Запуск:  uvw run --gui-script setup.py   |   run.bat   |   dist\\wsl-claude-guard.exe
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse
try:
    import winreg
except ImportError:
    winreg = None  # type: ignore

import pystray
import webview
from PIL import Image

# Пути: BUNDLE_DIR — ресурсы внутри PyInstaller, ROOT_DIR — корень проекта (.env), SRC_DIR — src/
if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    _exe_dir = Path(sys.executable).resolve().parent
    ROOT_DIR = _exe_dir.parent if (_exe_dir.name.lower() == "dist" and (_exe_dir.parent / "src").exists()) else _exe_dir
    SRC_DIR = ROOT_DIR / "src"
else:
    SRC_DIR = Path(__file__).resolve().parent
    ROOT_DIR = SRC_DIR.parent if SRC_DIR.name.lower() == "src" else SRC_DIR
    BUNDLE_DIR = SRC_DIR

ENV_FILE = ROOT_DIR / ".env"
UI_DIR = BUNDLE_DIR / "ui"
README_HTML = (ROOT_DIR / "readme.html") if (ROOT_DIR / "readme.html").exists() else (BUNDLE_DIR / "readme.html")
ICON_ICO = (SRC_DIR / "assets" / "app.ico") if (SRC_DIR / "assets" / "app.ico").exists() else (BUNDLE_DIR / "assets" / "app.ico")
ICON_PNG = (SRC_DIR / "assets" / "app.png") if (SRC_DIR / "assets" / "app.png").exists() else (BUNDLE_DIR / "assets" / "app.png")

APP_TITLE = "WSL Claude Guard"
APP_USER_MODEL_ID = "wsl-claude-guard.app"

UBUNTU_2404_URL = (
    "https://cloud-images.ubuntu.com/wsl/releases/24.04/current/"
    "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"
)
UBUNTU_2404_FILENAME = "ubuntu-24.04-wsl-amd64.rootfs.tar.gz"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
GATE_OK_RE = re.compile(r"\[GATE OK\]\s+ip=([^\s]+)\s+loc=([^\s]+)(?:\s+colo=([^\s]*))?")
GATE_GEO_RE = re.compile(r"\[GATE GEO\]\s+country=([^|]+)\|\s*region=([^|]+)\|\s*city=([^|]+)\|\s*tz=(.+)")
STEP_MARKER_RE = re.compile(r"\[STEP\s+(\d+)\.(\d+)\]")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULTS: dict[str, str] = {
    "WSL_DISTRO": "ubuntu-claude",
    "WSL_DIR": r"C:\wsl\ubuntu-claude",
    "WSL_IMAGE": r"C:\wsl\ubuntu-24.04-wsl-amd64.rootfs.tar.gz",
    "WSL_USER": "ubuntu",
    "VPN_URI": "",
    "VPN_SERVER_IP": "",
    "XRAY_VERSION": "latest",
    "EXPECTED_IP": "",
    "EXPECTED_LOC": "US",
    "EXPECTED_REGION": "",
    "EXPECTED_CITY": "",
    "EXPECTED_COLO": "",
    "DNS_SERVER": "https://8.8.8.8/dns-query",
    "TIMEZONE": "auto",
    "LOCALE": "en_US.UTF-8",
    "TRAFFIC_MODE": "all_vpn",
    "LOG_MAX_MB": "10",
    "INSTALL_CLAUDE_CLI": "1",
    "FORWARD_PORTS": "3000,5173,8000,8080",
    "FS_ACCESS_MODE": "trusted",
    "TRUSTED_MOUNTS": "",
    "GUI_BACKEND": "x11",
    "TRAY_ON_CLOSE": "1",
    "START_MINIMIZED": "0",
}

FIELD_META: list[dict[str, str]] = [
    {"key": "WSL_DISTRO", "label": "Имя WSL-дистрибутива", "desc": "Имя системы в wsl -l -v (например ubuntu-claude)"},
    {"key": "WSL_DIR", "label": "Папка диска (ext4.vhdx)", "desc": "Где хранится виртуальный диск Linux (лучше SSD 15+ ГБ)"},
    {"key": "WSL_IMAGE", "label": "Образ Ubuntu (.wsl / .tar.gz)", "desc": "Любой образ Ubuntu 24.04+ (Проводник или авто-скачивание 24.04 LTS)"},
    {"key": "WSL_USER", "label": "Пользователь Linux", "desc": "Обычный пользователь для песочницы Brave и Claude (sudo без пароля)"},
    {"key": "VPN_URI", "label": "VPN ссылка (VLESS / HY2)", "desc": "vless:// или hysteria2:// из v2rayN / Hiddify"},
    {"key": "VPN_SERVER_IP", "label": "Входной IPv4 VPN-сервера", "desc": "Адрес подключения Xray / sing-box (ipv4_only, не выходной IP)"},
    {"key": "XRAY_VERSION", "label": "Версия ядра VLESS (Xray)", "desc": "latest или конкретный релиз XTLS/Xray-core (если сервер на старой версии)"},
    {"key": "EXPECTED_IP", "label": "Ожидаемый выходной IP", "desc": "Поле ip= с https://claude.ai/cdn-cgi/trace (например 198.51.100.10)"},
    {"key": "EXPECTED_LOC", "label": "Ожидаемая страна (loc)", "desc": "Код страны с trace/Geo-IP (US, NL, DE…)"},
    {"key": "EXPECTED_REGION", "label": "Ожидаемый штат / регион", "desc": "Например New Jersey, California (авто по IP в окне VPN, можно пусто)"},
    {"key": "EXPECTED_CITY", "label": "Ожидаемый город", "desc": "Например Newark, New York (авто по IP в окне VPN, можно пусто)"},
    {"key": "EXPECTED_COLO", "label": "Узел Cloudflare (colo)", "desc": "Поле colo= (например EWR), можно оставить пустым"},
    {"key": "DNS_SERVER", "label": "DNS (DoH / DoT / UDP)", "desc": "По умолчанию Google DoH по IP: https://8.8.8.8/dns-query"},
    {"key": "TIMEZONE", "label": "Часовой пояс", "desc": "auto — синхронизация по IP VPN, либо America/New_York"},
    {"key": "TRAFFIC_MODE", "label": "Режим «мини-ТСПУ»", "desc": "all_vpn (блок .ru / IPv6 / STUN) или strict (белый список доменов)"},
    {"key": "FORWARD_PORTS", "label": "Проброс портов (Win←WSL)", "desc": "Dev-порты на Windows localhost: 3000,5173,8000 или 8080:80"},
    {"key": "FS_ACCESS_MODE", "label": "Доступ к ФС Windows", "desc": "trusted — только выбранные папки (/mnt/c скрыт); all — все диски Windows"},
    {"key": "TRUSTED_MOUNTS", "label": "Разрешённые папки (mount)", "desc": "Пары Win⇒Ubuntu, например C:\\dev\\projects=>/projects (подпапки доступны)"},
    {"key": "LOG_MAX_MB", "label": "Лимит лога (МБ)", "desc": "Максимальный размер /var/log/claude-guard/sing-box.log"},
    {"key": "INSTALL_CLAUDE_CLI", "label": "Claude Code CLI", "desc": "1 — ставить консольный claude, 0 — только Desktop"},
    {"key": "GUI_BACKEND", "label": "Графика WSLg (X11/Wayland)", "desc": "x11 — стабильный режим для Brave и Claude с GPU (рекомендуется); wayland — нативный Wayland"},
]

INSTALL_STEPS = [
    {"title": "Образ Ubuntu", "subs": ["Импорт / проверка WSL", "Копирование .env и иконки"]},
    {"title": "Система и приложения", "subs": ["Локаль, git и Zsh (OMZ)", "Xray-core и sing-box", "Браузер Brave EN-US", "Claude Desktop и CLI", "Службы systemd и порты"]},
    {"title": "Перезапуск WSL", "subs": ["Остановка дистрибутива", "Активация systemd"]},
    {"title": "VPN и проверка", "subs": ["Запуск xray / sing-box", "Проверка claude.ai/trace"]},
]
INSTALL_TOTAL_SUBS = sum(len(s["subs"]) for s in INSTALL_STEPS)


# ---------------------------------------------------------------------------
# Win32 helpers: AppUserModelID, бесшовная тёмная шапка Win11, своя иконка
# ---------------------------------------------------------------------------
def setup_win32_appid() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def apply_win32_window_style(title: str, ico_path: Path) -> None:
    """Безопасно применяет тёмную шапку Win11 и иконку (64-bit ctypes + async PostMessageW)."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW.restype = wintypes.BOOL
        dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        hwnd = None
        for _ in range(40):
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                break
            time.sleep(0.08)
        if not hwnd:
            return

        # Тёмная тема Win11 + бесшовный цвет шапки #202020 (BGR = 0x00202020)
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        caption_bgr = ctypes.c_uint(0x00202020)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_bgr), ctypes.sizeof(caption_bgr))
        text_bgr = ctypes.c_uint(0x00F3F3F3)
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_bgr), ctypes.sizeof(text_bgr))
        border_bgr = ctypes.c_uint(0x00323232)
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_bgr), ctypes.sizeof(border_bgr))

        # Своя иконка через неблокирующий PostMessageW (исключает deadlock с UI-потоком)
        if ico_path.exists():
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x00000010
            WM_SETICON = 0x0080
            hicon_big = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
            hicon_small = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            if hicon_big:
                user32.PostMessageW(hwnd, WM_SETICON, 1, hicon_big)
            if hicon_small:
                user32.PostMessageW(hwnd, WM_SETICON, 0, hicon_small)
    except Exception:
        pass


def get_max_monitor_refresh_hz() -> int:
    """Определяет максимальную текущую частоту обновления мониторов Windows (EnumDisplaySettingsW, без WMI/админа)."""
    if sys.platform != "win32":
        return 60
    try:
        class _DEVMODEW(ctypes.Structure):
            _fields_ = [
                ("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD),
                ("dmDriverVersion", wintypes.WORD), ("dmSize", wintypes.WORD),
                ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD),
                ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long),
                ("dmDisplayOrientation", wintypes.DWORD), ("dmDisplayFixedOutput", wintypes.DWORD),
                ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32),
                ("dmLogPixels", wintypes.WORD), ("dmBitsPerPel", wintypes.DWORD),
                ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD),
                ("dmICMMethod", wintypes.DWORD), ("dmICMIntent", wintypes.DWORD),
                ("dmMediaType", wintypes.DWORD), ("dmDitherType", wintypes.DWORD),
                ("dmReserved1", wintypes.DWORD), ("dmReserved2", wintypes.DWORD),
                ("dmPanningWidth", wintypes.DWORD), ("dmPanningHeight", wintypes.DWORD),
            ]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        max_hz = 60
        for idx in range(1, 17):
            if user32.EnumDisplaySettingsW(f"\\\\.\\DISPLAY{idx}", -1, ctypes.byref(dm)):
                freq = int(dm.dmDisplayFrequency)
                if 60 <= freq <= 240 and freq > max_hz:
                    max_hz = freq
        return max_hz
    except Exception:
        return 60


def sync_wslg_refresh_rate() -> tuple[int, bool]:
    """Если монитор > 60 Гц, прописывает WESTON_RDP_MONITOR_REFRESH_RATE в %USERPROFILE%\\.wslgconfig (без админа)."""
    hz = get_max_monitor_refresh_hz()
    if sys.platform != "win32" or hz <= 60:
        return hz, False

    cfg_path = Path.home() / ".wslgconfig"
    target_line = f"WESTON_RDP_MONITOR_REFRESH_RATE={hz}"
    lines = cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines() if cfg_path.exists() else []

    sec_idx = next((i for i, ln in enumerate(lines) if ln.strip().lower() == "[system-distro-env]"), None)
    if sec_idx is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(["[system-distro-env]", target_line])
        cfg_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return hz, True

    end_idx = len(lines)
    for i in range(sec_idx + 1, len(lines)):
        if lines[i].strip().startswith("["):
            end_idx = i
            break
        if lines[i].strip().upper().startswith("WESTON_RDP_MONITOR_REFRESH_RATE="):
            if lines[i].strip() == target_line:
                return hz, False
            lines[i] = target_line
            cfg_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            return hz, True

    lines.insert(end_idx, target_line)
    cfg_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return hz, True


def build_small_icon_data_url(png_path: Path) -> str:
    """Генерирует миниатюру 64x64 (~3 КБ) для шапки окна вместо 512 КБ в каждом IPC-вызове."""
    if not png_path.exists():
        return ""
    try:
        with Image.open(png_path) as im:
            small = im.convert("RGBA").resize((64, 64), Image.LANCZOS)
            buf = io.BytesIO()
            small.save(buf, format="PNG", optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/png;base64,{b64}"
    except Exception:
        return ""


_UI_INCLUDE_RE = re.compile(
    r"^[ \t]*(?:/\*\s*@include\s+([^\s*]+)\s*\*/|//\s*@include\s+(\S+)|<!--\s*@include\s+([^\s>]+)\s*-->)[ \t]*$",
    re.MULTILINE,
)


def load_ui_html(ui_dir: Path, icon_data_url: str) -> str:
    """Собирает модульный интерфейс src/ui/ (index.html + CSS + Vue 3 компоненты) без локального HTTP-сервера."""
    base = ui_dir.resolve()
    index_path = base / "index.html"
    if not index_path.exists():
        raise FileNotFoundError(f"Не найден шаблон интерфейса: {index_path}")

    def _replace(match: re.Match[str]) -> str:
        rel = match.group(1) or match.group(2) or match.group(3)
        target = (base / rel).resolve()
        if base not in target.parents or not target.is_file():
            raise FileNotFoundError(f"Не найден компонент UI: {rel} ({target})")
        text = target.read_text(encoding="utf-8")
        if target.suffix.lower() == ".js":
            text = re.sub(r"</script", r"<\/script", text, flags=re.IGNORECASE)
        return text

    html = _UI_INCLUDE_RE.sub(_replace, index_path.read_text(encoding="utf-8"))
    return html.replace("__ICON_DATA_URL__", icon_data_url)


# ---------------------------------------------------------------------------
# .env I/O и вспомогательные функции
# ---------------------------------------------------------------------------
def load_env(path: Path) -> dict[str, str]:
    data = dict(DEFAULTS)
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def save_env(path: Path, cfg: dict[str, str]) -> None:
    content = f"""# Сгенерировано WSL Claude Guard (setup.py)

# --- Параметры WSL-дистрибутива -----------------------------------------------
WSL_DISTRO={cfg["WSL_DISTRO"]}
WSL_DIR={cfg["WSL_DIR"]}
WSL_IMAGE={cfg["WSL_IMAGE"]}
WSL_USER={cfg["WSL_USER"]}

# --- VPN-подключение (внутри изолированного netns claude-vpn) -----------------
VPN_URI={cfg["VPN_URI"]}
VPN_SERVER_IP={cfg["VPN_SERVER_IP"]}
XRAY_VERSION={cfg["XRAY_VERSION"]}

# --- Ожидаемый выход на https://claude.ai/cdn-cgi/trace + Geo-IP --------------
EXPECTED_IP={cfg["EXPECTED_IP"]}
EXPECTED_LOC={cfg["EXPECTED_LOC"]}
EXPECTED_REGION={cfg["EXPECTED_REGION"]}
EXPECTED_CITY={cfg["EXPECTED_CITY"]}
EXPECTED_COLO={cfg["EXPECTED_COLO"]}

# --- Окружение, порты, трей и политика «мини-ТСПУ» ----------------------------
DNS_SERVER={cfg["DNS_SERVER"]}
TIMEZONE={cfg["TIMEZONE"]}
LOCALE={cfg["LOCALE"]}
TRAFFIC_MODE={cfg["TRAFFIC_MODE"]}
LOG_MAX_MB={cfg["LOG_MAX_MB"]}
INSTALL_CLAUDE_CLI={cfg["INSTALL_CLAUDE_CLI"]}
FORWARD_PORTS={cfg["FORWARD_PORTS"]}
FS_ACCESS_MODE={cfg["FS_ACCESS_MODE"]}
TRUSTED_MOUNTS={cfg["TRUSTED_MOUNTS"]}
GUI_BACKEND={cfg["GUI_BACKEND"]}
TRAY_ON_CLOSE={cfg["TRAY_ON_CLOSE"]}
START_MINIMIZED={cfg["START_MINIMIZED"]}
"""
    path.write_text(content, encoding="utf-8", newline="\n")


def mask_uri(uri: str) -> str:
    if not uri:
        return "(не задан)"
    try:
        u = urlparse(uri)
        user = u.username or ""
        masked = (user[:4] + "…" + user[-4:]) if len(user) > 10 else "***"
        port = f":{u.port}" if u.port else ""
        return f"{u.scheme}://{masked}@{u.hostname or '?'}{port}?…"
    except Exception:
        return uri[:24] + "…"


def inspect_vpn_uri(uri: str) -> dict:
    try:
        u = urlparse(uri.strip())
        scheme = u.scheme.lower()
        if scheme not in ("vless", "hysteria2", "hy2"):
            return {"ok": False, "summary": f"Неподдерживаемый протокол '{scheme}' (нужен vless:// или hysteria2://)", "resolved": ""}
        if not u.hostname:
            return {"ok": False, "summary": "В ссылке не указан хост сервера", "resolved": ""}
        if not u.username:
            return {"ok": False, "summary": "В ссылке не указан UUID / пароль", "resolved": ""}
        qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        port = u.port or 443
        sec = qs.get("security", "tls" if scheme != "vless" else "none")
        net = qs.get("type", "udp" if scheme != "vless" else "tcp")
        sni = qs.get("sni") or u.hostname
        resolved = ""
        try:
            infos = socket.getaddrinfo(u.hostname, None, socket.AF_INET, socket.SOCK_STREAM)
            if infos:
                resolved = infos[0][4][0]
        except Exception:
            pass
        return {
            "ok": True,
            "summary": f"{scheme.upper()} · {u.hostname}:{port} · security={sec} · type={net} · sni={sni}",
            "resolved": resolved,
        }
    except Exception as e:
        return {"ok": False, "summary": f"Ошибка разбора URI: {e}", "resolved": ""}


_FORBIDDEN_LINUX_EXACT = {
    "/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64",
    "/libx32", "/lost+found", "/media", "/mnt", "/opt", "/proc", "/root", "/run",
    "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var",
}
_FORBIDDEN_LINUX_PREFIXES = (
    "/bin/", "/boot/", "/dev/", "/etc/", "/lib/", "/lib32/", "/lib64/",
    "/media/", "/mnt/", "/proc/", "/root/", "/run/", "/sbin/", "/sys/",
    "/usr/", "/var/",
)
_FORBIDDEN_WIN_ROOTS = {
    "windows", "program files", "program files (x86)", "programdata",
    "system volume information", "$recycle.bin", "recovery", "users",
}
_BAD_PATH_CHARS_RE = re.compile(r'["\'`$;\|\r\n<>\*\?]')
_LINUX_PATH_RE = re.compile(r"^/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
_WIN_PATH_RE = re.compile(r"^[A-Za-z]:\\.+")


def parse_trusted_mounts(raw: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for part in (raw or "").split(";"):
        part = part.strip()
        if not part or "=>" not in part:
            continue
        w, l = part.split("=>", 1)
        items.append({"win": w.strip(), "linux": l.strip()})
    return items


def format_trusted_mounts(items: list[dict[str, str]]) -> str:
    cleaned = []
    for it in items:
        w = str(it.get("win") or "").strip().replace("/", "\\").rstrip("\\")
        l = str(it.get("linux") or "").strip()
        if len(l) > 1:
            l = l.rstrip("/")
        if w or l:
            cleaned.append(f"{w}=>{l}")
    return ";".join(cleaned)


def validate_trusted_mounts(items: list[dict[str, str]], check_exists: bool = True) -> dict:
    """Строгий валидатор пар Windows-папка => точка монтирования Ubuntu."""
    errors: list[dict] = []
    warnings: list[dict] = []
    norm_items: list[dict[str, str]] = []
    seen_win: dict[str, int] = {}
    seen_linux: dict[str, int] = {}

    for idx, it in enumerate(items):
        raw_w = str(it.get("win") or "").strip().replace("/", "\\")
        raw_l = str(it.get("linux") or "").strip()
        if not raw_w and not raw_l:
            continue
        w = raw_w.rstrip("\\") if len(raw_w) > 3 else raw_w
        l = raw_l.rstrip("/") if len(raw_l) > 1 else raw_l

        row_err = []
        if not w:
            row_err.append("Укажите путь к папке Windows")
        elif "=>" in w or _BAD_PATH_CHARS_RE.search(w):
            row_err.append("Путь Windows содержит запрещённые символы")
        elif not _WIN_PATH_RE.match(w) or len(w) <= 3:
            row_err.append("Нужна конкретная папка с диском (например C:\\dev\\projects), корень диска (C:\\) запрещён")
        else:
            rel_after_drive = w[3:].strip("\\").lower()
            first_seg = rel_after_drive.split("\\", 1)[0]
            if rel_after_drive in _FORBIDDEN_WIN_ROOTS or first_seg in ("windows", "program files", "program files (x86)", "programdata", "system volume information", "$recycle.bin", "recovery"):
                row_err.append("Системные папки Windows (Windows, Program Files, Users целиком) монтировать запрещено")
            elif check_exists and sys.platform == "win32" and not Path(w).is_dir():
                row_err.append(f"Папка не найдена на диске: {w}")

        if not l:
            row_err.append("Укажите путь в Ubuntu (например /projects)")
        elif not l.startswith("/"):
            row_err.append("Путь в Ubuntu должен начинаться с / (например /projects)")
        elif ".." in l.split("/") or "//" in raw_l:
            row_err.append("Путь в Ubuntu не должен содержать '..' или '//'")
        elif not _LINUX_PATH_RE.match(l):
            row_err.append("В пути Ubuntu разрешены только латиница, цифры, '-', '_', '.' и '/' (без пробелов)")
        elif l in _FORBIDDEN_LINUX_EXACT or any(l.startswith(p) for p in _FORBIDDEN_LINUX_PREFIXES):
            row_err.append(f"Системный путь {l} запрещён — выберите свой (например /projects или /home/ubuntu/work)")

        w_low = w.lower()
        if w_low and w_low in seen_win:
            row_err.append("Дубликат папки Windows")
        if l and l in seen_linux:
            row_err.append(f"Точка монтирования {l} уже занята другой строкой")

        if row_err:
            errors.append({"index": idx, "message": "; ".join(row_err)})
        else:
            seen_win[w_low] = idx
            seen_linux[l] = idx
            norm_items.append({"win": w, "linux": l})

    # Проверка перекрытий точек монтирования Linux (/projects и /projects/sub) и вложенных Windows-папок
    for i, a in enumerate(norm_items):
        for j, b in enumerate(norm_items):
            if i == j:
                continue
            if b["linux"].startswith(a["linux"] + "/"):
                errors.append({
                    "index": seen_linux[b["linux"]],
                    "message": f"Перекрытие точек монтирования: {b['linux']} внутри {a['linux']}",
                })
            if b["win"].lower().startswith(a["win"].lower() + "\\"):
                warnings.append({
                    "index": seen_win[b["win"].lower()],
                    "message": f"Папка уже находится внутри {a['win']} (подпапки монтируются автоматически)",
                })

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "items": norm_items}


def _push_file_to_wsl(
    distro: str,
    local_path: Path,
    remote_path: str,
    chmod: str = "",
    normalize_lf: bool = True,
) -> bool:
    """Копирует файл в WSL через stdin — работает даже при [automount] enabled=false (без /mnt/c)."""
    try:
        data = local_path.read_bytes()
        if normalize_lf:
            data = data.replace(b"\r\n", b"\n")
        cmd_str = f"mkdir -p \"$(dirname '{remote_path}')\" && cat > '{remote_path}'"
        if chmod:
            cmd_str += f" && chmod {chmod} '{remote_path}'"
        sub_env = dict(os.environ)
        sub_env["WSL_UTF8"] = "1"
        r = subprocess.run(
            ["wsl", "-d", distro, "-u", "root", "--", "bash", "-c", cmd_str],
            input=data,
            capture_output=True,
            env=sub_env,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        return r.returncode == 0
    except Exception:
        return False


def get_powershell_exe() -> str:
    return shutil.which("pwsh") or shutil.which("powershell") or "powershell"


def _read_service_start(name: str) -> int | None:
    """Читает тип запуска службы Windows из реестра без прав админа (2=Auto, 3=Manual, 4=Disabled, None=нет)."""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{name}") as k:
            val, _ = winreg.QueryValueEx(k, "Start")
            return int(val)
    except Exception:
        return None


def check_system_prereqs(wsl_dir: str, wsl_ver_raw: str = "") -> list[dict[str, str]]:
    """Быстрая (без прав админа) диагностика Windows 11, BIOS-виртуализации, Hyper-V/VMP, WSLg и диска."""
    checks: list[dict[str, str]] = []
    if sys.platform != "win32":
        return checks

    # 1. Версия Windows (для WSLg-окон нужна Windows 11 build >= 22000)
    build = 0
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
                build = int(winreg.QueryValueEx(k, "CurrentBuildNumber")[0])
        except Exception:
            pass
    if build >= 22000:
        checks.append({"id": "win", "title": f"Windows 11 (сборка {build})", "status": "ok", "detail": "Поддерживает WSL 2/3 и графические окна WSLg."})
    elif build >= 19041:
        checks.append({"id": "win", "title": f"Windows 10 (сборка {build})", "status": "warn", "detail": "WSL 2 работает, но окна Claude Desktop / Brave через WSLg полноценно поддерживаются только на Windows 11."})
    else:
        checks.append({"id": "win", "title": f"Устаревшая сборка Windows ({build or '?'})", "status": "err", "detail": "Для WSL 2/3 требуется Windows 11 (или минимум Windows 10 2004+)."})

    # 2. Аппаратная виртуализация в BIOS (Intel VT-x / AMD SVM + SLAT)
    k32 = ctypes.windll.kernel32
    virt_fw = bool(k32.IsProcessorFeaturePresent(21))   # PF_VIRT_FIRMWARE_ENABLED
    slat_ok = bool(k32.IsProcessorFeaturePresent(28))   # PF_SECOND_LEVEL_ADDRESS_TRANSLATION
    if virt_fw and slat_ok:
        checks.append({"id": "bios", "title": "Виртуализация CPU (BIOS VT-x / AMD-V + SLAT)", "status": "ok", "detail": "Аппаратная виртуализация включена и готова."})
    elif virt_fw and not slat_ok:
        checks.append({"id": "bios", "title": "Виртуализация CPU (нет SLAT / EPT)", "status": "warn", "detail": "VT-x/AMD-V включён, но не определена поддержка SLAT. На старых CPU WSL 2 может не запуститься."})
    else:
        checks.append({"id": "bios", "title": "Отключена виртуализация в BIOS/UEFI", "status": "err", "detail": "Перезагрузите ПК, зайдите в BIOS/UEFI (Del / F2) и включите Intel VT-x (Virtualization Technology) или AMD SVM (SVM Mode). Без этого WSL 2/3 не заработает."})

    # 3. Платформа виртуальной машины (VirtualMachinePlatform / Hyper-V Host Compute)
    vmc = _read_service_start("vmcompute")
    hv = _read_service_start("HvHost")
    if vmc is not None and vmc != 4:
        checks.append({"id": "vmp", "title": "Платформа виртуальной машины (Hyper-V / VMP)", "status": "ok", "detail": "Служба vmcompute включена (полный Hyper-V на Windows Home не требуется)."})
    elif vmc == 4 or hv == 4:
        checks.append({"id": "vmp", "title": "Служба виртуализации (vmcompute) отключена", "status": "err", "detail": "Нажмите «Исправить автоматически (Админ)» ниже — скрипт включит VirtualMachinePlatform и гипервизор."})
    else:
        checks.append({"id": "vmp", "title": "Не включена «Платформа виртуальной машины»", "status": "err", "detail": "Компонент VirtualMachinePlatform (низкоуровневый Hyper-V для WSL 2/3) не установлен. Нажмите «Исправить автоматически (Админ)» и перезагрузите ПК."})

    # 4. Служба WSL и состояние гипервизора (wsl --status + WSLService)
    wsl_svc = _read_service_start("WSLService")
    wsl_bin = shutil.which("wsl")
    wsl_status_txt = ""
    if wsl_bin:
        try:
            r = subprocess.run(["wsl", "--status"], capture_output=True, timeout=5, creationflags=CREATE_NO_WINDOW)
            raw = r.stdout + b"\n" + r.stderr
            wsl_status_txt = raw.decode("utf-16-le", errors="ignore").replace("\x00", "")
            if not wsl_status_txt.strip():
                wsl_status_txt = raw.decode("utf-8", errors="ignore")
        except Exception:
            pass
    low_st = wsl_status_txt.lower()
    if wsl_svc == 4 or "0x80070422" in low_st:
        checks.append({"id": "wslsvc", "title": "Служба WSLService отключена (0x80070422)", "status": "err", "detail": "Служба WSL выключена в Windows. Нажмите «Исправить автоматически (Админ)»."})
    elif not wsl_bin:
        checks.append({"id": "wslsvc", "title": "WSL не установлен", "status": "err", "detail": "Нажмите «Исправить автоматически (Админ)» и перезагрузите ПК один раз."})
    elif "0x80370102" in low_st or "virtual machine platform" in low_st or "платформ" in low_st and "виртуальн" in low_st:
        checks.append({"id": "wslsvc", "title": "Гипервизор WSL не запущен (0x80370102)", "status": "err", "detail": "Включите VirtualMachinePlatform + bcdedit /set hypervisorlaunchtype auto (кнопка «Исправить автоматически») и проверьте VT-x/SVM в BIOS."})
    elif wsl_ver_raw and "wslg" not in wsl_ver_raw.lower():
        checks.append({"id": "wslsvc", "title": "Устаревший WSL (без WSLg)", "status": "warn", "detail": "Обновите WSL кнопкой «Исправить автоматически» (wsl --update), иначе окна Claude Desktop и Opera не откроются."})
    else:
        checks.append({"id": "wslsvc", "title": "WSL 2/3 и WSLg готовы", "status": "ok", "detail": "Служба WSL активна, графическая подсистема WSLg присутствует."})

    # 5. Диск и свободное место под виртуальный диск Linux (минимум 10 ГБ)
    try:
        target = Path(wsl_dir or r"C:\wsl\ubuntu-claude")
        drive_root = Path(target.anchor) if target.anchor else Path("C:\\")
        if not drive_root.exists():
            checks.append({"id": "disk", "title": f"Диск {drive_root} не найден на этом ПК", "status": "err", "detail": f"В настройках указан путь {target}, но диска {drive_root} нет. Выберите существующую папку (например C:\\wsl\\ubuntu-claude) в строке «Папка диска»."})
        else:
            free_gb = shutil.disk_usage(drive_root).free / (1024 ** 3)
            if free_gb >= 12:
                checks.append({"id": "disk", "title": f"Место на диске {drive_root} ({free_gb:.1f} ГБ свободно)", "status": "ok", "detail": "Достаточно места для Ubuntu, Opera и Claude Desktop."})
            elif free_gb >= 6:
                checks.append({"id": "disk", "title": f"Мало места на {drive_root} ({free_gb:.1f} ГБ)", "status": "warn", "detail": "Рекомендуется минимум 12–15 ГБ свободного места."})
            else:
                checks.append({"id": "disk", "title": f"Недостаточно места на {drive_root} ({free_gb:.1f} ГБ)", "status": "err", "detail": "Освободите минимум 10–15 ГБ или выберите другой диск в параметре «Папка диска»."})
    except Exception:
        pass

    return checks


def _local_provision_sha256() -> str:
    """SHA-256 текущего src/scripts/provision.sh (LF-нормализованного), совпадает с /etc/claude-guard/provision.sha256."""
    p = SRC_DIR / "scripts" / "provision.sh"
    if not p.exists():
        return ""
    try:
        return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return ""


def _exe_is_stale() -> bool:
    """Для собранного .exe проверяет, не новее ли исходники src/ на диске, чем сам .exe."""
    if not getattr(sys, "frozen", False):
        return False
    try:
        exe_mtime = Path(sys.executable).resolve().stat().st_mtime
        if not SRC_DIR.is_dir():
            return False
        for p in SRC_DIR.rglob("*"):
            if not p.is_file():
                continue
            rel = str(p.relative_to(SRC_DIR)).replace("\\", "/")
            if "__pycache__" in rel or rel.endswith(".pyc") or rel.startswith("build/"):
                continue
            if p.suffix.lower() in (".py", ".html", ".css", ".js"):
                if p.stat().st_mtime > exe_mtime + 2.0:
                    return True
        return False
    except OSError:
        return False


def _clean_pyinstaller_env() -> dict[str, str]:
    """Полностью очищает окружение от переменных и PATH-хвостов PyInstaller --onefile (Temp\\_MEI...)."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("_MEIPASS2", "PYTHONHOME", "PYTHONPATH") and not k.startswith("_PYI_")
    }
    if "PATH" in env:
        parts = [p for p in env["PATH"].split(os.pathsep) if p and not re.search(r"\\_MEI[0-9A-Za-z]+", p, re.I)]
        env["PATH"] = os.pathsep.join(parts)
    return env


def check_wsl_info(distro_name: str, wsl_dir: str = "") -> dict:
    if not shutil.which("wsl"):
        return {
            "wsl_ok": False,
            "wsl_ver": "WSL не установлен",
            "distros": [],
            "running_distros": [],
            "vpn_service": "unknown",
            "vpn_error": "",
            "live_trace": None,
            "live_geo": None,
            "needs_provision_update": False,
            "prereqs": check_system_prereqs(wsl_dir, ""),
        }
    ver = "WSL установлен"
    ver_raw = ""
    try:
        r = subprocess.run(["wsl", "--version"], capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW)
        txt = r.stdout.decode("utf-16-le", errors="ignore").strip() or r.stdout.decode("utf-8", errors="ignore").strip()
        ver_raw = txt
        first = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")
        if first:
            m = re.search(r"(\d+\.\d+\.\d+(?:\.\d+)?)", first)
            ver = f"WSL {m.group(1)}" if m else first
    except Exception:
        pass

    distros: list[str] = []
    try:
        r = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW)
        raw = r.stdout.decode("utf-16-le", errors="ignore").replace("\x00", "")
        distros = [x.strip() for x in raw.splitlines() if x.strip()]
    except Exception:
        pass

    running: list[str] = []
    try:
        r = subprocess.run(["wsl", "-l", "-q", "--running"], capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW)
        raw = r.stdout.decode("utf-16-le", errors="ignore").replace("\x00", "")
        running = [x.strip() for x in raw.splitlines() if x.strip()]
    except Exception:
        pass

    reprov_marker = ROOT_DIR / ".wcg-reprovision"
    vpn_service = "stopped"
    vpn_error = ""
    live_trace: dict | None = None
    live_geo: dict | None = None
    needs_provision_update = (distro_name in distros) and reprov_marker.exists()
    if distro_name in running:
        try:
            probe_script = (
                "st=$(systemctl is-active sing-box-claude.service 2>/dev/null | head -n 1 || true)\n"
                "printf '%s\\n' \"${st:-inactive}\"\n"
                "echo '---SHA---'\n"
                "cat /etc/claude-guard/provision.sha256 2>/dev/null || true\n"
                "echo '---ERR---'\n"
                "if [ \"$st\" != 'active' ]; then\n"
                "  if [ -s /etc/claude-guard/last-error ]; then\n"
                "    head -n 1 /etc/claude-guard/last-error\n"
                "  else\n"
                "    j=$(journalctl -u sing-box-claude.service -n 30 --no-pager -o cat 2>/dev/null | sed 's/\\x1b\\[[0-9;]*m//g' || true)\n"
                "    line=$(printf '%s\\n' \"$j\" | grep '\\[GATE FAIL\\]' | tail -n 1 || true)\n"
                "    [ -z \"$line\" ] && line=$(printf '%s\\n' \"$j\" | grep -v 'did not closed properly' | grep -E 'FATAL|ERROR' | tail -n 1 || true)\n"
                "    printf '%s\\n' \"$line\"\n"
                "  fi\n"
                "fi\n"
                "echo '---TRACE---'\n"
                "cat /run/claude-guard.trace 2>/dev/null || true\n"
                "echo '---GEO---'\n"
                "cat /run/claude-guard.geo 2>/dev/null || true\n"
            )
            r = subprocess.run(
                ["wsl", "-d", distro_name, "-u", "root", "--", "bash", "-s"],
                input=probe_script.encode("utf-8"),
                capture_output=True,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
            )
            out = r.stdout.decode("utf-8", errors="ignore")
            s_parts = out.split("---SHA---", 1)
            st = s_parts[0].strip().splitlines()[0].strip() if s_parts[0].strip() else ""
            vpn_service = "active" if st == "active" else (st or "inactive")
            rest = s_parts[1] if len(s_parts) > 1 else ""
            e_parts = rest.split("---ERR---", 1)
            remote_sha = e_parts[0].strip()
            rest = e_parts[1] if len(e_parts) > 1 else ""
            t_parts = rest.split("---TRACE---", 1)
            raw_err = ANSI_RE.sub("", t_parts[0]).strip()
            rest = t_parts[1] if len(t_parts) > 1 else ""
            g_parts = rest.split("---GEO---", 1)
            raw_trace = g_parts[0].strip()
            raw_geo = g_parts[1].strip() if len(g_parts) > 1 else ""

            if vpn_service != "active" and raw_err:
                vpn_error = re.sub(r"^\[GATE FAIL\]\s*", "", raw_err).strip()
            if vpn_service == "active" and raw_trace:
                tp = raw_trace.split("|")
                if len(tp) >= 2 and tp[0]:
                    live_trace = {"ip": tp[0], "loc": tp[1], "colo": tp[2] if len(tp) > 2 else ""}
            if vpn_service == "active" and raw_geo:
                mg = GATE_GEO_RE.search(raw_geo)
                if mg:
                    live_geo = {
                        "country": mg.group(1).strip(),
                        "region": mg.group(2).strip(),
                        "city": mg.group(3).strip(),
                        "tz": mg.group(4).strip(),
                    }

            local_sha = _local_provision_sha256()
            if local_sha:
                if remote_sha == local_sha:
                    needs_provision_update = False
                    if reprov_marker.exists():
                        reprov_marker.unlink(missing_ok=True)
                else:
                    needs_provision_update = True
        except Exception:
            vpn_service = "unknown"

    return {
        "wsl_ok": True,
        "wsl_ver": ver,
        "distros": distros,
        "running_distros": running,
        "vpn_service": vpn_service,
        "vpn_error": vpn_error,
        "live_trace": live_trace,
        "live_geo": live_geo,
        "needs_provision_update": needs_provision_update,
        "prereqs": check_system_prereqs(wsl_dir, ver_raw),
    }


def startup_lnk_path() -> Path:
    appdata = os.environ.get("APPDATA", str(Path.home()))
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "WSL Claude Guard.lnk"


def set_windows_autostart(enabled: bool) -> None:
    lnk = startup_lnk_path()
    if not enabled:
        if lnk.exists():
            lnk.unlink()
        return

    if getattr(sys, "frozen", False):
        target = str(Path(sys.executable).resolve())
    elif (ROOT_DIR / "dist" / "wsl-claude-guard.exe").exists():
        target = str((ROOT_DIR / "dist" / "wsl-claude-guard.exe").resolve())
    else:
        target = str((SRC_DIR / "run-dev.bat").resolve())

    ico = f"{ICON_ICO},0" if ICON_ICO.exists() else ""
    ps = (
        "$w = New-Object -ComObject WScript.Shell; "
        f"$s = $w.CreateShortcut('{str(lnk).replace(chr(39), chr(39)*2)}'); "
        f"$s.TargetPath = '{target.replace(chr(39), chr(39)*2)}'; "
        f"$s.WorkingDirectory = '{str(ROOT_DIR).replace(chr(39), chr(39)*2)}'; "
        + (f"$s.IconLocation = '{ico.replace(chr(39), chr(39)*2)}'; " if ico else "")
        + "$s.Save()"
    )
    subprocess.run([get_powershell_exe(), "-NoProfile", "-Command", ps], creationflags=CREATE_NO_WINDOW, check=False)


GUI_NOISE_PATTERNS = (
    "webgl1 blocklisted",
    "webgl2 blocklisted",
    "gpu_persistent_cache",
    "context_group.cc",
    "socket_manager.cc",
    "failed to resolve address for stun",
    "x-terminal-emulator has very limited support",
    "templates' doesn't exist",
    "modules directory is not accessible",
    "theme parsing error",
    "org.freedesktop.upower",
    "org.freedesktop.secrets",
    "org.gnome.keyring",
    "gnome-keyring-daemon",
    "couldn't access control socket",
    "xdg-desktop-portal",
    "partner_bookmarks",
    "dbus-daemon[",
    "libva error",
    "mesa:",
    "spiregistry",
    "pw.conf",
)


def _is_gui_noise(line: str) -> bool:
    low = line.lower()
    return any(p in low for p in GUI_NOISE_PATTERNS)


class WslgWinSpaceBridge:
    """Починка Win+Space в окнах WSLg (RAIL_WINDOW): переводит Win+Space в прямой WM_INPUTLANGCHANGEREQUEST,
    как Alt+Shift, чтобы раскладка в Claude Desktop / Brave менялась мгновенно без Alt+Tab."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._stop_evt = threading.Event()
        self._cb_ref = None

    def start(self) -> None:
        if sys.platform != "win32" or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="wslg-winspace", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if sys.platform == "win32" and self._tid:
            try:
                u32 = ctypes.windll.user32
                u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                u32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass

    def _run(self) -> None:
        try:
            u32 = ctypes.windll.user32
            k32 = ctypes.windll.kernel32

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
            u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
            u32.SetWindowsHookExW.restype = wintypes.HHOOK
            u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            u32.CallNextHookEx.restype = ctypes.c_ssize_t
            u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            u32.GetForegroundWindow.restype = wintypes.HWND
            u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u32.GetWindowThreadProcessId.restype = wintypes.DWORD
            u32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
            u32.GetKeyboardLayout.restype = wintypes.HKL
            u32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(wintypes.HKL)]
            u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            u32.GetAsyncKeyState.restype = ctypes.c_short
            u32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
            u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
            k32.GetCurrentThreadId.restype = wintypes.DWORD

            self._tid = int(k32.GetCurrentThreadId())
            cls_buf = ctypes.create_unicode_buffer(64)
            swallow_space_up = False

            def _cycle_rail_layout(hwnd: int, reverse: bool) -> None:
                tid = u32.GetWindowThreadProcessId(hwnd, None)
                cur = int(u32.GetKeyboardLayout(tid) or 0)
                cnt = int(u32.GetKeyboardLayoutList(0, None) or 0)
                if cnt < 2:
                    return
                arr = (wintypes.HKL * cnt)()
                u32.GetKeyboardLayoutList(cnt, arr)
                hkls = [int(x) for x in arr]
                idx = -1
                for i, h in enumerate(hkls):
                    if h == cur:
                        idx = i
                        break
                if idx < 0:
                    cur_lo = cur & 0xFFFF
                    for i, h in enumerate(hkls):
                        if (h & 0xFFFF) == cur_lo:
                            idx = i
                            break
                step = -1 if reverse else 1
                nxt = hkls[(idx + step) % len(hkls)] if idx >= 0 else hkls[0]
                u32.PostMessageW(hwnd, 0x0050, 0, nxt)  # WM_INPUTLANGCHANGEREQUEST

            def _hook(nCode: int, wParam: int, lParam: int) -> int:
                nonlocal swallow_space_up
                if nCode >= 0 and lParam:
                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    if not (kb.flags & 0x10) and kb.vkCode == 0x20:  # VK_SPACE, not injected
                        if wParam in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
                            win_down = bool((u32.GetAsyncKeyState(0x5B) & 0x8000) or (u32.GetAsyncKeyState(0x5C) & 0x8000))
                            if win_down and not (u32.GetAsyncKeyState(0x11) & 0x8000) and not (u32.GetAsyncKeyState(0x12) & 0x8000):
                                hwnd = u32.GetForegroundWindow()
                                if hwnd and u32.GetClassNameW(hwnd, cls_buf, 64) and cls_buf.value == "RAIL_WINDOW":
                                    rev = bool(u32.GetAsyncKeyState(0x10) & 0x8000)
                                    _cycle_rail_layout(hwnd, rev)
                                    # Маскируем одиночное отпускание Win (как AutoHotkey #MenuMaskKey), чтобы не открывалось меню Пуск
                                    u32.keybd_event(0xE8, 0, 0, 0)
                                    u32.keybd_event(0xE8, 0, 0x0002, 0)
                                    swallow_space_up = True
                                    return 1
                        elif wParam in (0x0101, 0x0105) and swallow_space_up:  # WM_KEYUP / WM_SYSKEYUP
                            swallow_space_up = False
                            return 1
                return int(u32.CallNextHookEx(None, nCode, wParam, lParam))

            cb = HOOKPROC(_hook)
            self._cb_ref = cb
            hhk = u32.SetWindowsHookExW(13, cb, None, 0)  # WH_KEYBOARD_LL
            if not hhk:
                return
            try:
                msg = wintypes.MSG()
                while not self._stop_evt.is_set():
                    res = u32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if res <= 0:
                        break
            finally:
                u32.UnhookWindowsHookEx(hhk)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Обновление приложения с GitHub (без перекачки ZIP и без потери .env)
# ---------------------------------------------------------------------------
UPDATE_REPO = "yesfedor/wsl-claude-code-desktop"
UPDATE_ZIP_URL = f"https://github.com/{UPDATE_REPO}/archive/refs/heads/main.zip"
UPDATE_ROOT_FILES = ("build.bat", "readme.html", "README.md", ".env.example")
UPDATE_TEXT_EXT = {".py", ".ps1", ".sh", ".html", ".css", ".js", ".bat", ".md", ".json", ".yml", ".txt"}


def _update_rel_ok(rel: str) -> bool:
    """Только код приложения: src/** и пара корневых файлов. .env, dist, lnk и т.п. никогда не трогаем."""
    rel = rel.replace("\\", "/")
    if "__pycache__" in rel or rel.endswith(".pyc") or rel.startswith("src/build/"):
        return False
    return rel in UPDATE_ROOT_FILES or rel.startswith("src/")


def _update_norm(rel: str, data: bytes) -> bytes:
    if Path(rel).suffix.lower() in UPDATE_TEXT_EXT or rel == ".env.example":
        return data.replace(b"\r\n", b"\n")
    return data


def analyze_update_zip(zip_path: Path, out_dir: Path, target_root: Path) -> dict:
    """Сравнивает архив GitHub с локальными файлами (без учёта CRLF/LF); изменённые файлы кладёт в out_dir."""
    changed: list[str] = []
    remote_files: set[str] = set()
    with zipfile.ZipFile(zip_path) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if not infos:
            raise RuntimeError("Архив обновления пуст")
        prefix = infos[0].filename.split("/", 1)[0] + "/"
        for info in infos:
            if not info.filename.startswith(prefix):
                continue
            rel = info.filename[len(prefix):]
            if not _update_rel_ok(rel):
                continue
            remote_files.add(rel)
            data = zf.read(info)
            local = target_root / rel
            if local.exists():
                try:
                    if _update_norm(rel, local.read_bytes()) == _update_norm(rel, data):
                        continue
                except OSError:
                    pass
            staged = out_dir / rel
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(data)
            changed.append(rel)

    # Находим устаревшие удалённые файлы UI (например старый src/ui.html или удалённые компоненты в src/ui/)
    removed: list[str] = []
    legacy_ui = target_root / "src" / "ui.html"
    if legacy_ui.is_file() and "src/ui.html" not in remote_files:
        removed.append("src/ui.html")
    local_ui_dir = target_root / "src" / "ui"
    if local_ui_dir.is_dir():
        for p in local_ui_dir.rglob("*"):
            if p.is_file():
                rel = str(p.relative_to(target_root)).replace("\\", "/")
                if rel not in remote_files:
                    removed.append(rel)

    changed.sort()
    removed.sort()
    return {
        "files": changed,
        "removed": removed,
        "needs_reprovision": "src/scripts/provision.sh" in changed,
    }


# ---------------------------------------------------------------------------
# Backend API для pywebview + системный трей
# ---------------------------------------------------------------------------
class GuardBackend:
    def __init__(self) -> None:
        self._cfg: dict[str, str] = load_env(ENV_FILE)
        self._window: webview.Window | None = None
        self._tray: pystray.Icon | None = None
        self._kbd_bridge: WslgWinSpaceBridge | None = None
        self._busy: bool = False
        self._quitting: bool = False
        self._sys_info: dict = {
            "wsl_ok": None,
            "wsl_ver": "Проверка WSL…",
            "distros": [],
            "running_distros": [],
            "vpn_service": "checking",
            "needs_provision_update": False,
            "wsl_checking": True,
            "prereqs": [],
        }
        self._last_trace: dict | None = None
        self._last_geo: dict | None = None
        self._xray_releases_cache: list[dict[str, str]] | None = None
        self._eval_queue: queue.Queue[str] = queue.Queue()
        self._ready = False
        self._update_lock = threading.Lock()
        self._update_checking = False
        self._update_silent = True
        self._pending_update: dict | None = None
        self._update_tmp: Path | None = None
        threading.Thread(target=self._eval_loop, daemon=True).start()

    def _eval_loop(self) -> None:
        while True:
            script = self._eval_queue.get()
            if self._quitting:
                return
            if not self._window or not self._ready:
                continue
            try:
                self._window.evaluate_js(script)
            except Exception:
                pass

    def _eval(self, fn_name: str, *args) -> None:
        if not self._window or not self._ready:
            return
        encoded = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
        self._eval_queue.put(f"window.{fn_name} && window.{fn_name}({encoded})")

    def _notify(self, title: str, message: str) -> None:
        if self._tray:
            try:
                self._tray.notify(message, title)
            except Exception:
                pass

    def _js_log(self, text: str, cls: str = "") -> None:
        clean = ANSI_RE.sub("", text)
        if not cls:
            low = clean.lower()
            if "[gate ok]" in low or "[gate open]" in low or "готово!" in low or clean.startswith("✓"):
                cls = "log-ok"
            elif "[gate fail]" in low or "error" in low or "fatal" in low or "ошибка" in low or clean.startswith("✗"):
                cls = "log-err"
            elif "warn" in low or "предупреждение" in low:
                cls = "log-warn"
        self._eval("_appendLog", clean, cls)

    def _build_state_payload(self) -> dict:
        self._cfg = load_env(ENV_FILE)
        img_path = self._cfg.get("WSL_IMAGE", "")
        return {
            "cfg": self._cfg,
            "meta": FIELD_META,
            "wsl_ok": self._sys_info["wsl_ok"],
            "wsl_ver": self._sys_info["wsl_ver"],
            "wsl_checking": self._sys_info.get("wsl_checking", False),
            "distros": self._sys_info["distros"],
            "running_distros": self._sys_info.get("running_distros", []),
            "vpn_service": self._sys_info.get("vpn_service", "unknown"),
            "vpn_error": self._sys_info.get("vpn_error", ""),
            "needs_provision_update": bool(self._sys_info.get("needs_provision_update", False)),
            "prereqs": self._sys_info.get("prereqs", []),
            "last_trace": self._last_trace,
            "last_geo": self._last_geo,
            "env_exists": ENV_FILE.exists(),
            "image_exists": bool(img_path and Path(img_path).exists()),
            "masked_uri": mask_uri(self._cfg.get("VPN_URI", "")),
            "autostart": startup_lnk_path().exists(),
            "busy": self._busy,
        }

    def get_fast_state(self) -> dict:
        """Мгновенно (<5 мс) отдаёт конфигурацию без вызова wsl.exe — UI рисуется сразу."""
        self._ready = True
        return self._build_state_payload()

    def _sync_sys_info(self, info: dict) -> None:
        self._sys_info = info
        if info.get("vpn_service") != "active":
            self._last_trace = None
            self._last_geo = None
        else:
            if info.get("live_trace"):
                self._last_trace = info["live_trace"]
            if info.get("live_geo"):
                self._last_geo = info["live_geo"]

    def refresh_system_async(self) -> None:
        """В фоне проверяет WSL, системные требования, дистрибутивы и статус sing-box."""
        def worker() -> None:
            info = check_wsl_info(self._cfg.get("WSL_DISTRO", "ubuntu-claude"), self._cfg.get("WSL_DIR", ""))
            info["wsl_checking"] = False
            self._sync_sys_info(info)
            self._eval("_renderState", self._build_state_payload())

        threading.Thread(target=worker, daemon=True).start()

    def run_fix_prereqs(self) -> None:
        """Запускает src\\fix-wsl-prereqs.ps1 с повышением прав (UAC) для автовключения WSL/Hyper-V/VMP."""
        script = SRC_DIR / "fix-wsl-prereqs.ps1"
        if not script.exists():
            self._js_log("Скрипт src\\fix-wsl-prereqs.ps1 не найден.", "log-err")
            return
        ps = get_powershell_exe()
        try:
            subprocess.Popen(
                [
                    ps,
                    "-NoProfile",
                    "-Command",
                    f"Start-Process -FilePath '{ps}' -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"{script}\"'",
                ],
                creationflags=CREATE_NO_WINDOW,
            )
            self._js_log("Запущена авто-настройка WSL / VirtualMachinePlatform (подтвердите запрос UAC).", "log-info")
        except Exception as e:
            self._js_log(f"Не удалось запустить настройку от Администратора: {e}", "log-err")

    def copy_text(self, text: str) -> bool:
        ps = get_powershell_exe()
        subprocess.run(
            [ps, "-NoProfile", "-Command", "[Console]::InputEncoding=[Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text.encode("utf-8"),
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return True

    def set_field(self, key: str, value: str) -> dict:
        self._cfg = load_env(ENV_FILE)
        self._cfg[key] = value
        save_env(ENV_FILE, self._cfg)
        extra_note = ""
        if key == "GUI_BACKEND" and self._cfg.get("WSL_DISTRO") in self._sys_info.get("distros", []):
            if _push_file_to_wsl(self._cfg["WSL_DISTRO"], ENV_FILE, "/etc/claude-guard/config.env", chmod="600"):
                extra_note = " (применится при следующем запуске Claude / Brave)"
        st = self._build_state_payload()
        st["_log"] = f"Сохранено: {key} = {mask_uri(value) if key == 'VPN_URI' else value}{extra_note}"
        return st

    def set_autostart(self, enabled: bool) -> dict:
        set_windows_autostart(bool(enabled))
        st = self._build_state_payload()
        st["_log"] = f"Автозапуск с Windows 11: {'включён' if enabled else 'отключён'}"
        return st

    def hide_to_tray(self) -> None:
        if self._window:
            self._window.hide()

    def open_readme(self) -> None:
        if README_HTML.exists():
            os.startfile(str(README_HTML))
        else:
            self._js_log("Файл readme.html не найден рядом со скриптом.", "log-warn")

    def get_readme_html(self) -> dict:
        """Возвращает HTML офлайн-инструкции с встроенной иконкой для показа в модалке внутри приложения."""
        if not README_HTML.exists():
            return {"ok": False, "error": "Файл readme.html не найден."}
        try:
            html = README_HTML.read_text(encoding="utf-8")
            icon_url = build_small_icon_data_url(ICON_PNG)
            if icon_url:
                html = html.replace('src="src/assets/app.png"', f'src="{icon_url}"')
            return {"ok": True, "html": html}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def pick_trusted_folder(self) -> dict | None:
        """Открывает диалог выбора Windows-папки для доверенного монтирования в Ubuntu."""
        if not self._window:
            return None
        dlg = getattr(getattr(webview, "FileDialog", None), "FOLDER", getattr(webview, "FOLDER_DIALOG", 20))
        res = self._window.create_file_dialog(dlg, directory=str(Path.home()))
        if not res:
            return None
        chosen = Path(res[0] if isinstance(res, (list, tuple)) else res)
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", chosen.name.strip()).strip("-").lower() or "shared"
        if f"/{slug}" in _FORBIDDEN_LINUX_EXACT:
            slug = f"win-{slug}"
        return {"win": str(chosen), "suggested_linux": f"/{slug}"}

    def validate_mounts(self, items: list[dict[str, str]]) -> dict:
        return validate_trusted_mounts(items, check_exists=True)

    def save_mounts(self, mode: str, items: list[dict[str, str]], apply_now: bool) -> dict:
        mode = "all" if str(mode).strip().lower() == "all" else "trusted"
        val = validate_trusted_mounts(items, check_exists=True)
        if not val["ok"]:
            return {"ok": False, "errors": val["errors"], "warnings": val["warnings"]}

        self._cfg = load_env(ENV_FILE)
        old_mode = self._cfg.get("FS_ACCESS_MODE", "trusted")
        self._cfg["FS_ACCESS_MODE"] = mode
        self._cfg["TRUSTED_MOUNTS"] = format_trusted_mounts(val["items"])
        save_env(ENV_FILE, self._cfg)
        self._js_log(
            f"Доступ к ФС сохранён: режим={mode}, папок={len(val['items'])}",
            "log-ok",
        )
        st = self._build_state_payload()
        distro = self._cfg["WSL_DISTRO"]
        if apply_now and distro in self._sys_info.get("distros", []):
            mode_changed = old_mode != mode
            self._apply_mounts_bg(distro, mode_changed)
        return {"ok": True, "state": st, "warnings": val["warnings"]}

    def _apply_mounts_bg(self, distro: str, mode_changed: bool) -> None:
        if self._busy:
            self._js_log("Дождитесь завершения текущей операции…", "log-warn")
            return

        def worker() -> None:
            self._busy = True
            title = "Применение настроек доступа к папкам Windows"
            self._eval("_onTaskStart", {"title": title, "kind": "mounts", "steps": []})
            self._js_log(f"--- {title} ---", "log-info")
            try:
                if not _push_file_to_wsl(distro, ENV_FILE, "/etc/claude-guard/config.env", chmod="600"):
                    raise RuntimeError("Не удалось передать .env внутрь WSL")
                if not _push_file_to_wsl(distro, SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", chmod="755"):
                    raise RuntimeError("Не удалось обновить claude-gate.sh внутри WSL")

                sub_env = dict(os.environ)
                sub_env["WSL_UTF8"] = "1"
                r = subprocess.run(
                    ["wsl", "-d", distro, "-u", "root", "--", "/usr/local/bin/claude-gate.sh", "apply-mounts"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=sub_env,
                    timeout=45,
                    creationflags=CREATE_NO_WINDOW,
                )
                out = (r.stdout or "") + "\n" + (r.stderr or "")
                restart_needed = mode_changed or ("[MOUNTS RESTART_NEEDED]" in out)
                for ln in out.splitlines():
                    if ln.strip():
                        self._js_log(ln)
                if r.returncode != 0:
                    raise RuntimeError(f"apply-mounts завершился с кодом {r.returncode}")

                if restart_needed:
                    self._js_log(f"==> Перезапускаю только '{distro}' для применения [automount] в /etc/wsl.conf...", "log-info")
                    subprocess.run(["wsl", "--terminate", distro], creationflags=CREATE_NO_WINDOW, check=False)
                    time.sleep(2.0)
                    r2 = subprocess.run(
                        [
                            "wsl", "-d", distro, "-u", "root", "--", "bash", "-c",
                            "systemctl start claude-mounts.service 2>/dev/null || /usr/local/bin/claude-gate.sh apply-mounts; "
                            "systemctl start claude-netns.service; "
                            "if [ \"$(cat /etc/claude-guard/transport.mode 2>/dev/null)\" = 'xray' ]; then systemctl restart xray-claude.service; fi; "
                            "systemctl restart sing-box-claude.service claude-portfwd.service",
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=sub_env,
                        timeout=60,
                        creationflags=CREATE_NO_WINDOW,
                    )
                    for ln in ((r2.stdout or "") + "\n" + (r2.stderr or "")).splitlines():
                        if ln.strip():
                            self._js_log(ln)

                self._sys_info = check_wsl_info(distro, self._cfg.get("WSL_DIR", ""))
                self._sys_info["wsl_checking"] = False
                summary = (
                    "Настройки папок применены, дистрибутив перезапущен (режим /mnt/c обновлён)."
                    if restart_needed
                    else "Доверенные папки смонтированы на лету (без перезапуска WSL)."
                )
                self._js_log(summary, "log-ok")
                self._eval("_onTaskEnd", {"ok": True, "code": 0, "title": title, "kind": "mounts", "summary": summary, "trace": None})
            except Exception as e:
                self._js_log(f"Ошибка применения папок: {e}", "log-err")
                self._eval("_onTaskEnd", {"ok": False, "code": 1, "title": title, "kind": "mounts", "summary": str(e), "trace": None})
            finally:
                self._busy = False
                self._eval("_renderState", self._build_state_payload())

        threading.Thread(target=worker, daemon=True).start()

    # ----- Обновление приложения -----------------------------------------------------
    def check_updates(self, silent: bool = False) -> None:
        """Скачивает актуальный архив с GitHub и сравнивает с локальными файлами. Результат — в window._onUpdateResult."""
        with self._update_lock:
            if self._busy:
                if not silent:
                    self._eval("_onUpdateResult", {
                        "ok": False,
                        "silent": False,
                        "error": "Сейчас выполняется другая операция. Дождитесь её завершения и повторите проверку.",
                    })
                return
            if self._update_checking:
                # Если шла тихая фоновая проверка, а юзер нажал кнопку вручную — покажем ему результат по завершении!
                if not silent:
                    self._update_silent = False
                return
            self._update_checking = True
            self._update_silent = bool(silent)

        def worker() -> None:
            res: dict
            try:
                if not (ROOT_DIR / "src").is_dir():
                    raise RuntimeError("Рядом с программой нет папки src — автообновление недоступно. Скачайте ZIP заново и распакуйте целиком.")
                with self._update_lock:
                    old_tmp = self._update_tmp
                    self._update_tmp = None
                if old_tmp:
                    shutil.rmtree(old_tmp, ignore_errors=True)
                tmp = Path(tempfile.mkdtemp(prefix="wcg-update-"))
                with self._update_lock:
                    self._update_tmp = tmp
                zpath = tmp / "main.zip"
                req = urllib.request.Request(UPDATE_ZIP_URL, headers={"User-Agent": "wsl-claude-guard-updater/1.0"})
                with urllib.request.urlopen(req, timeout=20) as resp, open(zpath, "wb") as out:
                    shutil.copyfileobj(resp, out)
                info = analyze_update_zip(zpath, tmp / "staged", ROOT_DIR)
                frozen = bool(getattr(sys, "frozen", False))
                exe_stale = _exe_is_stale() if frozen else False
                all_files = list(info["files"])
                if exe_stale and not all_files:
                    all_files = ["dist/wsl-claude-guard.exe (пересборка из обновлённых исходников)"]
                with self._update_lock:
                    self._pending_update = {
                        "dir": tmp / "staged",
                        "files": info["files"],
                        "removed": info["removed"],
                        "exe_stale": exe_stale,
                    }
                res = {
                    "ok": True,
                    "available": bool(info["files"] or info["removed"] or exe_stale),
                    "files": all_files,
                    "removed": info["removed"],
                    "exe_stale": exe_stale,
                    "is_git_repo": (ROOT_DIR / ".git").exists(),
                    "needs_reprovision": info["needs_reprovision"],
                    "frozen": frozen,
                }
            except urllib.error.URLError:
                res = {"ok": False, "error": "Не удалось связаться с GitHub. Проверьте интернет (или включите VPN) и повторите."}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            finally:
                with self._update_lock:
                    was_silent = self._update_silent
                    self._update_checking = False
            res["silent"] = bool(was_silent)
            self._eval("_onUpdateResult", res)

        threading.Thread(target=worker, daemon=True).start()

    def _sync_scripts_into_distro(self, distro: str, changed_files: list[str]) -> bool:
        """Копирует обновлённые скрипты в WSL через stdin и при изменении render-singbox.py сразу применяет конфиги."""
        ok1 = _push_file_to_wsl(distro, SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", chmod="755")
        ok2 = _push_file_to_wsl(distro, SRC_DIR / "scripts" / "render-singbox.py", "/usr/local/bin/render-singbox.py", chmod="755")
        if not (ok1 and ok2):
            return False
        if "src/scripts/render-singbox.py" in changed_files:
            sub_env = dict(os.environ)
            sub_env["WSL_UTF8"] = "1"
            cmd = (
                "python3 /usr/local/bin/render-singbox.py && "
                "if [ \"$(cat /etc/claude-guard/transport.mode 2>/dev/null)\" = 'xray' ]; then "
                "systemctl restart xray-claude.service 2>/dev/null || true; fi && "
                "systemctl restart sing-box-claude.service 2>/dev/null || true"
            )
            r = subprocess.run(
                ["wsl", "-d", distro, "-u", "root", "--", "bash", "-c", cmd],
                capture_output=True,
                env=sub_env,
                timeout=35,
                creationflags=CREATE_NO_WINDOW,
            )
            return r.returncode == 0
        return True

    def apply_update(self) -> None:
        """Копирует скачанные файлы поверх проекта (.env не трогается), синхронизирует скрипты в WSL и пересобирает .exe."""
        with self._update_lock:
            if self._busy or self._update_checking:
                self._js_log("Дождитесь завершения текущей операции…", "log-warn")
                return
            pend = self._pending_update
            if not pend or not (pend.get("files") or pend.get("removed") or pend.get("exe_stale")):
                self._js_log("Нет загруженного обновления — сначала нажмите «Проверить обновления».", "log-warn")
                return
            # Атомарно забираем staged-обновление и помечаем занятость, чтобы check_updates не удалил tmp
            self._busy = True
            self._pending_update = None
            tmp_dir = self._update_tmp
            self._update_tmp = None

        def worker() -> None:
            title = "Обновление приложения"
            self._eval("_onTaskStart", {"title": title, "kind": "update", "steps": []})
            self._js_log(f"--- {title} ---", "log-info")
            restart_app = False
            try:
                files = pend.get("files") or []
                removed = pend.get("removed") or []
                for rel in files:
                    dst = ROOT_DIR / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(pend["dir"] / rel, dst)
                    self._js_log(f"  обновлён: {rel}")

                for rel in removed:
                    old_p = ROOT_DIR / rel
                    if old_p.is_file():
                        old_p.unlink(missing_ok=True)
                        self._js_log(f"  удалён устаревший: {rel}")

                if "src/scripts/provision.sh" in files:
                    try:
                        (ROOT_DIR / ".wcg-reprovision").write_text(_local_provision_sha256() + "\n", encoding="utf-8")
                    except OSError:
                        pass

                self._cfg = load_env(ENV_FILE)
                distro = self._cfg.get("WSL_DISTRO", "")
                if distro and distro in self._sys_info.get("distros", []) and (
                    "src/scripts/claude-gate.sh" in files or "src/scripts/render-singbox.py" in files
                ):
                    synced = self._sync_scripts_into_distro(distro, files)
                    self._js_log(
                        "  скрипты и конфиги VPN внутри Ubuntu обновлены" if synced else "  не удалось синхронизировать скрипты внутри Ubuntu (нажмите «Обновить среду Ubuntu»)",
                        "log-ok" if synced else "log-warn",
                    )

                frozen = bool(getattr(sys, "frozen", False))
                extra = " После перезапуска появится кнопка «Обновить среду Ubuntu» для применения новых пакетов внутри WSL." if "src/scripts/provision.sh" in files else ""
                if frozen:
                    summary = f"Обновлено файлов: {len(files)}. Приложение пересобирается и само перезапустится через ~30 секунд.{extra}"
                    script = SRC_DIR / "update-rebuild.ps1"
                    if not script.exists():
                        raise RuntimeError("Не найден src\\update-rebuild.ps1 — запустите build.bat вручную.")
                    flags = CREATE_NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                    subprocess.Popen(
                        [get_powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-ParentPid", str(os.getpid())],
                        creationflags=flags,
                        close_fds=True,
                        cwd=str(ROOT_DIR),
                        env=_clean_pyinstaller_env(),
                    )
                    restart_app = True
                else:
                    summary = f"Обновлено файлов: {len(files)}. Перезапустите программу вручную.{extra}"

                if tmp_dir:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                self._js_log(summary, "log-ok")
                self._eval("_onTaskEnd", {"ok": True, "code": 0, "title": title, "kind": "update", "summary": summary, "trace": None})
                self._eval("_onUpdateResult", {"ok": True, "available": False, "files": [], "silent": True})
            except Exception as e:
                self._js_log(f"Ошибка обновления: {e}", "log-err")
                self._eval("_onTaskEnd", {"ok": False, "code": 1, "title": title, "kind": "update", "summary": str(e), "trace": None})
            finally:
                self._busy = False
                self._eval("_renderState", self._build_state_payload())
            if restart_app:
                time.sleep(0.8)
                self.quit_app()
                time.sleep(0.4)
                os._exit(0)

        threading.Thread(target=worker, daemon=True).start()

    def show_window(self) -> None:
        if self._window:
            self._window.show()
            self._window.restore()
            self.refresh_system_async()

    def pick_wsl_dir(self) -> dict | None:
        if not self._window:
            return None
        cur = self._cfg.get("WSL_DIR", "")
        init_dir = str(Path(cur).parent) if cur and Path(cur).parent.exists() else str(Path.home())
        dlg = getattr(getattr(webview, "FileDialog", None), "FOLDER", getattr(webview, "FOLDER_DIALOG", 20))
        res = self._window.create_file_dialog(dlg, directory=init_dir)
        if not res:
            return None
        chosen = Path(res[0] if isinstance(res, (list, tuple)) else res)
        distro = self._cfg.get("WSL_DISTRO", "ubuntu-claude")
        if chosen.name.lower() != distro.lower() and any(chosen.iterdir()):
            chosen = chosen / distro
        return self.set_field("WSL_DIR", str(chosen))

    def pick_wsl_image(self) -> dict | None:
        if not self._window:
            return None
        cur = self._cfg.get("WSL_IMAGE", "")
        init_dir = str(Path(cur).parent) if cur and Path(cur).parent.exists() else str(ROOT_DIR)
        dlg = getattr(getattr(webview, "FileDialog", None), "OPEN", getattr(webview, "OPEN_DIALOG", 10))
        res = self._window.create_file_dialog(
            dlg,
            directory=init_dir,
            file_types=("Образы WSL (*.wsl;*.tar.gz;*.tgz;*.tar)", "Все файлы (*.*)"),
        )
        if not res:
            return None
        return self.set_field("WSL_IMAGE", str(Path(res[0] if isinstance(res, (list, tuple)) else res)))

    def parse_vpn(self, uri: str) -> dict:
        return inspect_vpn_uri(uri)

    def lookup_geo_ip(self, ip: str) -> dict:
        """Определяет страну, штат/регион, город и часовой пояс по выходному IP (ipinfo.io -> ipwho.is)."""
        ip = (ip or "").strip()
        if not ip:
            return {"ok": False, "error": "Сначала укажите выходной IP (EXPECTED_IP)"}
        # 1. ipinfo.io/<ip>/json
        try:
            req = urllib.request.Request(f"https://ipinfo.io/{ip}/json", headers={"User-Agent": "wsl-claude-guard/1.0"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                d = json.loads(resp.read().decode("utf-8", errors="replace"))
            if d.get("country") or d.get("city") or d.get("region"):
                return {
                    "ok": True,
                    "ip": d.get("ip") or ip,
                    "country": str(d.get("country") or "").upper(),
                    "region": str(d.get("region") or ""),
                    "city": str(d.get("city") or ""),
                    "timezone": str(d.get("timezone") or ""),
                    "org": str(d.get("org") or ""),
                }
        except Exception:
            pass
        # 2. Фоллбэк: ipwho.is/<ip>
        try:
            req = urllib.request.Request(f"https://ipwho.is/{ip}", headers={"User-Agent": "wsl-claude-guard/1.0"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                d = json.loads(resp.read().decode("utf-8", errors="replace"))
            if d.get("success"):
                tz = (d.get("timezone") or {}).get("id") if isinstance(d.get("timezone"), dict) else ""
                org = (d.get("connection") or {}).get("isp") if isinstance(d.get("connection"), dict) else ""
                return {
                    "ok": True,
                    "ip": d.get("ip") or ip,
                    "country": str(d.get("country_code") or "").upper(),
                    "region": str(d.get("region") or ""),
                    "city": str(d.get("city") or ""),
                    "timezone": str(tz or ""),
                    "org": str(org or ""),
                }
        except Exception:
            pass
        return {"ok": False, "error": f"Не удалось получить Geo-данные для {ip} (проверьте интернет или IP)"}

    def _calc_install_pct(self, step_idx: int, sub_idx: int) -> int:
        done_before = sum(len(INSTALL_STEPS[i]["subs"]) for i in range(step_idx))
        return max(5, min(96, int(((done_before + sub_idx + 0.5) / INSTALL_TOTAL_SUBS) * 100)))

    def _run_bg(
        self,
        title: str,
        cmd: list[str],
        kind: str = "generic",
        refresh_after: bool = False,
        notify_done: bool = False,
        pre_sync: list[tuple[Path, str, str]] | None = None,
    ) -> None:
        if self._busy:
            self._js_log("Дождитесь завершения текущей операции…", "log-warn")
            return

        def worker() -> None:
            self._busy = True
            steps = INSTALL_STEPS if kind == "install" else []
            step_idx = 0
            sub_idx = 0
            found_trace: dict | None = None
            last_err_line = ""

            self._eval("_onTaskStart", {"title": title, "kind": kind, "steps": steps})
            self._js_log(f"--- {title} ---", "log-info")
            try:
                if pre_sync:
                    distro = self._cfg["WSL_DISTRO"]
                    for local_p, remote_p, mode in pre_sync:
                        if not _push_file_to_wsl(distro, local_p, remote_p, chmod=mode):
                            raise RuntimeError(f"Не удалось передать {local_p.name} внутрь {distro}")
                sub_env = dict(os.environ)
                sub_env["WSL_UTF8"] = "1"
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(ROOT_DIR),
                    env=sub_env,
                    creationflags=CREATE_NO_WINDOW,
                )
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    line = ANSI_RE.sub("", raw_line).rstrip("\r\n")

                    # Явные маркеры этапов [STEP s.sub] (не путаются с выводом apt-get)
                    if kind == "install":
                        sm = STEP_MARKER_RE.search(line)
                        if sm:
                            s_i = max(0, min(len(INSTALL_STEPS) - 1, int(sm.group(1)) - 1))
                            sub_i = max(0, min(len(INSTALL_STEPS[s_i]["subs"]) - 1, int(sm.group(2)) - 1))
                            step_idx, sub_idx = s_i, sub_i
                            self._eval(
                                "_onTaskProgress",
                                {
                                    "step": step_idx,
                                    "sub": sub_idx,
                                    "label": f"{INSTALL_STEPS[step_idx]['title']} — {INSTALL_STEPS[step_idx]['subs'][sub_idx]}",
                                    "pct": self._calc_install_pct(step_idx, sub_idx),
                                },
                            )
                            continue

                    self._js_log(line)

                    # Перехватываем [GATE OK] и [GATE GEO] для живого индикатора VPN в шапке
                    m = GATE_OK_RE.search(line)
                    if m:
                        found_trace = {"ip": m.group(1), "loc": m.group(2), "colo": m.group(3) or ""}
                        self._last_trace = found_trace
                        self._sys_info["vpn_service"] = "active"
                    mg = GATE_GEO_RE.search(line)
                    if mg:
                        self._last_geo = {
                            "country": mg.group(1).strip(),
                            "region": mg.group(2).strip(),
                            "city": mg.group(3).strip(),
                            "tz": mg.group(4).strip(),
                        }

                    if "[GATE FAIL]" in line or "FATAL" in line or "Exception:" in line:
                        last_err_line = line

                rc = proc.wait()
                ok = rc == 0
                if ok:
                    self._js_log(f"Готово: {title} (код 0)", "log-ok")
                else:
                    self._js_log(f"Ошибка: {title} завершилось с кодом {rc}", "log-err")

                if refresh_after:
                    info = check_wsl_info(self._cfg.get("WSL_DISTRO", "ubuntu-claude"), self._cfg.get("WSL_DIR", ""))
                    info["wsl_checking"] = False
                    if not ok and last_err_line and not info.get("vpn_error"):
                        info["vpn_error"] = re.sub(r"^\[GATE FAIL\]\s*", "", last_err_line).strip()
                    self._sync_sys_info(info)

                summary = self._build_completion_summary(kind, ok, rc, found_trace, last_err_line)
                self._eval(
                    "_onTaskEnd",
                    {
                        "ok": ok,
                        "code": rc,
                        "title": title,
                        "kind": kind,
                        "summary": summary,
                        "trace": found_trace,
                    },
                )
                self._eval("_renderState", self._build_state_payload())

                if notify_done:
                    self._notify(
                        "WSL Claude Guard — готово" if ok else "WSL Claude Guard — ошибка",
                        summary,
                    )
            except Exception as e:
                self._js_log(f"Ошибка запуска: {e}", "log-err")
                self._eval(
                    "_onTaskEnd",
                    {
                        "ok": False,
                        "code": -1,
                        "title": title,
                        "kind": kind,
                        "summary": str(e),
                        "trace": None,
                    },
                )
            finally:
                self._busy = False
                self._eval("_renderState", self._build_state_payload())

        threading.Thread(target=worker, daemon=True).start()

    def _build_completion_summary(
        self, kind: str, ok: bool, rc: int, trace: dict | None, last_err: str
    ) -> str:
        if not ok:
            clean = re.sub(r"^\[GATE FAIL\]\s*", "", last_err or "").strip()
            return clean or f"Операция завершилась с кодом {rc}. Подробности в журнале ниже."
        if kind == "install":
            ip_txt = f" Выходной IP: {trace['ip']} ({trace['loc']})." if trace else ""
            return f"Дистрибутив {self._cfg['WSL_DISTRO']} установлен и настроен.{ip_txt} Можно запускать Claude Desktop или Brave EN-US."
        if kind == "status":
            if trace:
                colo = f", {trace['colo']}" if trace.get("colo") else ""
                return f"VPN защищён и работает: {trace['ip']} ({trace['loc']}{colo})."
            return "Статус обновлён. Проверьте детали в журнале ниже."
        if kind == "vpn":
            if trace:
                return f"Настройки VPN применены. Выходной IP: {trace['ip']} ({trace['loc']})."
            return "Настройки VPN применены."
        if kind == "xray":
            return f"Установлено ядро Xray-core ({self._cfg.get('XRAY_VERSION', 'latest')}) и перезапущен VPN."
        if kind == "dns":
            return f"DNS обновлён ({self._cfg.get('DNS_SERVER', '')}) и sing-box перезапущен."
        if kind == "ports":
            return f"Проброс портов обновлён ({self._cfg.get('FORWARD_PORTS') or 'выключен'})."
        if kind == "shortcuts":
            return "Ярлыки (.lnk) созданы в папке lnk\\ рядом со скриптом."
        if kind == "desktop":
            return "Команда запуска Claude Desktop выполнена."
        if kind == "opera":
            return "Окно Brave EN-US запущено внутри изолированного claude-vpn."
        if kind == "cleanip":
            return "В Brave EN-US открыт cleanip.io — проверьте чистоту IP, WebRTC, отпечаток и таймзону перед работой с Claude."
        if kind == "files":
            return "Проводник (pcmanfm) запущен внутри изолированного claude-vpn."
        if kind == "stop":
            return f"Среда {self._cfg['WSL_DISTRO']} остановлена — окна WSL закрыты, оперативная память освобождена."
        return "Операция успешно завершена."

    def _wsl_bash_cmd(self, bash_cmd: str) -> list[str]:
        return ["wsl", "-d", self._cfg["WSL_DISTRO"], "-u", "root", "--", "bash", "-c", bash_cmd]

    def save_vpn(self, payload: dict, apply_now: bool) -> dict:
        self._cfg = load_env(ENV_FILE)
        old_xray = self._cfg.get("XRAY_VERSION", "latest")
        for k, v in payload.items():
            self._cfg[k] = v
        new_xray = (self._cfg.get("XRAY_VERSION") or "latest").strip()
        if new_xray != "latest" and not new_xray.startswith("v"):
            new_xray = "v" + new_xray
        self._cfg["XRAY_VERSION"] = new_xray
        save_env(ENV_FILE, self._cfg)
        self._js_log(
            f"VPN сохранён: server={self._cfg['VPN_SERVER_IP'] or 'auto'}, expected={self._cfg['EXPECTED_IP'] or 'any'}/{self._cfg['EXPECTED_LOC']}, xray={new_xray}",
            "log-ok",
        )
        st = self._build_state_payload()
        if apply_now and self._cfg["WSL_DISTRO"] in self._sys_info["distros"]:
            xray_step = (
                f"/usr/local/bin/claude-gate.sh install-xray '{new_xray}' && "
                if new_xray != old_xray
                else ""
            )
            extra = (
                "python3 /usr/local/bin/render-singbox.py && "
                + xray_step
                + "if [ \"$(cat /etc/claude-guard/transport.mode 2>/dev/null)\" = 'xray' ]; then "
                "if ! systemctl restart xray-claude.service; then "
                "echo '--- Причина ошибки xray-claude.service (journalctl) ---' >&2; "
                "journalctl -u xray-claude.service -n 12 --no-pager -o cat >&2 || true; exit 1; fi; "
                "else systemctl stop xray-claude.service 2>/dev/null || true; fi && "
                "if ! systemctl restart sing-box-claude.service; then "
                "echo '--- Причина ошибки sing-box-claude.service (journalctl) ---' >&2; "
                "journalctl -u sing-box-claude.service -n 12 --no-pager -o cat >&2 || true; exit 1; fi && "
                "/usr/local/bin/claude-gate.sh status"
            )
            files = [
                (ENV_FILE, "/etc/claude-guard/config.env", "600"),
                (SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", "755"),
                (SRC_DIR / "scripts" / "render-singbox.py", "/usr/local/bin/render-singbox.py", "755"),
            ]
            self._run_bg(
                "Применение настроек VPN",
                self._wsl_bash_cmd(extra),
                kind="vpn",
                refresh_after=True,
                notify_done=True,
                pre_sync=files,
            )
        return st

    def get_xray_releases(self) -> list[dict[str, str]]:
        """Возвращает список релизов XTLS/Xray-core (из GitHub API с кэшем и офлайн-фоллбэком)."""
        if self._xray_releases_cache is not None:
            return self._xray_releases_cache

        items: list[dict[str, str]] = [
            {"tag": "latest", "label": "latest — последний стабильный релиз (по умолчанию)"}
        ]
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/XTLS/Xray-core/releases?per_page=20",
                headers={"User-Agent": "wsl-claude-guard/1.0", "Accept": "application/vnd.github+json"},
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            for rel in data:
                tag = str(rel.get("tag_name") or "").strip()
                if not tag:
                    continue
                pub = str(rel.get("published_at") or "")[:10]
                pre = " [pre]" if rel.get("prerelease") else ""
                items.append({"tag": tag, "label": f"{tag}{pre}" + (f"  ({pub})" if pub else "")})
            if len(items) > 1:
                self._xray_releases_cache = items
                return items
        except Exception:
            pass

        # Фоллбэк, если GitHub API недоступен или лимит исчерпан
        fallback = ["v26.9.8", "v25.10.15", "v25.8.3", "v25.6.8", "v25.3.6", "v24.12.31", "v24.11.30", "v1.8.24"]
        for tag in fallback:
            items.append({"tag": tag, "label": f"{tag}  (список по умолчанию)"})
        return items

    def save_xray_version(self, ver: str, apply_now: bool) -> dict:
        ver = (ver or "latest").strip()
        if ver != "latest" and not ver.startswith("v"):
            ver = "v" + ver
        st = self.set_field("XRAY_VERSION", ver)
        if apply_now and self._cfg["WSL_DISTRO"] in self._sys_info["distros"]:
            files = [
                (ENV_FILE, "/etc/claude-guard/config.env", "600"),
                (SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", "755"),
            ]
            self._run_bg(
                f"Установка Xray-core ({ver})",
                self._wsl_bash_cmd(f"/usr/local/bin/claude-gate.sh install-xray '{ver}'"),
                kind="xray",
                refresh_after=True,
                notify_done=True,
                pre_sync=files,
            )
        return st

    def save_dns(self, dns_val: str) -> dict:
        st = self.set_field("DNS_SERVER", dns_val)
        if self._cfg["WSL_DISTRO"] in self._sys_info["distros"]:
            extra = (
                "python3 /usr/local/bin/render-singbox.py && "
                "systemctl restart sing-box-claude.service && "
                "/usr/local/bin/claude-gate.sh status"
            )
            self._run_bg(
                f"Применение DNS ({dns_val})",
                self._wsl_bash_cmd(extra),
                kind="dns",
                refresh_after=True,
                pre_sync=[(ENV_FILE, "/etc/claude-guard/config.env", "600")],
            )
        return st

    def save_ports(self, ports_val: str) -> dict:
        st = self.set_field("FORWARD_PORTS", ports_val)
        if self._cfg["WSL_DISTRO"] in self._sys_info["distros"]:
            extra = "systemctl restart claude-portfwd.service && systemctl status claude-portfwd.service --no-pager -n 5"
            self._run_bg(
                f"Обновление проброса портов ({ports_val or 'выкл'})",
                self._wsl_bash_cmd(extra),
                kind="ports",
                pre_sync=[(ENV_FILE, "/etc/claude-guard/config.env", "600")],
            )
        return st

    def download_ubuntu(self) -> None:
        if self._busy:
            self._js_log("Дождитесь завершения текущей операции…", "log-warn")
            return

        def worker() -> None:
            self._busy = True
            target_dir = Path(self._cfg["WSL_DIR"]).parent if self._cfg.get("WSL_DIR") else ROOT_DIR
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / UBUNTU_2404_FILENAME
            self._eval("_onTaskStart", {"title": "Загрузка Ubuntu 24.04 LTS", "kind": "download", "steps": []})
            self._js_log(f"Скачиваю официальный образ Ubuntu 24.04 LTS в {dest}…", "log-info")
            try:
                req = urllib.request.Request(UBUNTU_2404_URL, headers={"User-Agent": "wsl-claude-setup/1.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    last_pct = -1
                    tmp = dest.with_suffix(".part")
                    with open(tmp, "wb") as out:
                        while True:
                            chunk = resp.read(512 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            done += len(chunk)
                            if total:
                                pct = int(done * 100 / total)
                                if pct != last_pct:
                                    last_pct = pct
                                    lbl = f"Загрузка: {pct}% ({done / 1048576:.0f} / {total / 1048576:.0f} МБ)"
                                    self._eval("_onTaskProgress", {"step": 0, "label": lbl, "pct": pct})
                                    if pct % 10 == 0:
                                        self._js_log("  " + lbl)
                    tmp.replace(dest)
                self.set_field("WSL_IMAGE", str(dest))
                self._js_log("Образ Ubuntu 24.04 LTS скачан!", "log-ok")
                self._eval(
                    "_onTaskEnd",
                    {
                        "ok": True,
                        "code": 0,
                        "title": "Загрузка Ubuntu 24.04 LTS",
                        "kind": "download",
                        "summary": f"Образ сохранён в {dest}. Теперь можно запускать установку.",
                        "trace": None,
                    },
                )
                self._notify("WSL Claude Guard", "Образ Ubuntu 24.04 LTS загружен.")
            except Exception as e:
                self._js_log(f"Ошибка скачивания: {e}", "log-err")
                self._eval(
                    "_onTaskEnd",
                    {
                        "ok": False,
                        "code": 1,
                        "title": "Загрузка Ubuntu 24.04 LTS",
                        "kind": "download",
                        "summary": f"Не удалось скачать образ: {e}",
                        "trace": None,
                    },
                )
            finally:
                self._busy = False
                self._eval("_renderState", self._build_state_payload())

        threading.Thread(target=worker, daemon=True).start()

    def run_install(self) -> None:
        self._cfg = load_env(ENV_FILE)
        if not self._cfg.get("VPN_URI") or "REPLACE_" in self._cfg.get("VPN_URI", ""):
            self._eval(
                "_onTaskEnd",
                {
                    "ok": False,
                    "code": 1,
                    "title": "Не задана VPN-ссылка",
                    "kind": "validation",
                    "summary": "Сначала укажите вашу ссылку vless:// или hysteria2:// (кнопка «Настроить VPN»).",
                    "trace": None,
                },
            )
            return
        distro = self._cfg.get("WSL_DISTRO", "ubuntu-claude")
        img = self._cfg.get("WSL_IMAGE", "")
        if distro not in self._sys_info.get("distros", []) and (not img or not Path(img).exists()):
            self._eval(
                "_onTaskEnd",
                {
                    "ok": False,
                    "code": 1,
                    "title": "Не найден образ Ubuntu",
                    "kind": "validation",
                    "summary": "Сначала нажмите «Скачать 24.04» или выберите файл образа Ubuntu (.wsl / .tar.gz).",
                    "trace": None,
                },
            )
            return
        save_env(ENV_FILE, self._cfg)
        hz, changed = sync_wslg_refresh_rate()
        if changed:
            self._js_log(
                f"WSLg: в %USERPROFILE%\\.wslgconfig прописано {hz} Гц (подхватится после перезапуска WSL / ПК).",
                "log-info",
            )
        ps = get_powershell_exe()
        self._run_bg(
            f"Установка / обновление {self._cfg['WSL_DISTRO']}",
            [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SRC_DIR / "install.ps1")],
            kind="install",
            refresh_after=True,
            notify_done=True,
        )

    def _launch_gui_app(
        self, title: str, cmd: list[str], kind: str, pre_sync: list[tuple[Path, str, str]] | None = None
    ) -> None:
        """Запускает WSLg GUI-приложение (Claude Desktop / Brave / CleanIP / Проводник) БЕЗ блокировки кнопок Guard.
        Держит процесс wsl.exe живым, пока открыто окно приложения, иначе WSLg закрывает дочернее окно."""
        def worker() -> None:
            self._js_log(f"--- {title} ---", "log-info")
            announced = False
            found_trace: dict | None = None
            last_err = ""
            try:
                if pre_sync:
                    distro = self._cfg["WSL_DISTRO"]
                    for local_p, remote_p, mode in pre_sync:
                        _push_file_to_wsl(distro, local_p, remote_p, chmod=mode)
                sub_env = dict(os.environ)
                sub_env["WSL_UTF8"] = "1"
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=str(ROOT_DIR),
                    env=sub_env,
                    creationflags=CREATE_NO_WINDOW,
                )
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    line = ANSI_RE.sub("", raw_line).rstrip("\r\n")
                    if not line:
                        continue
                    # Известный безобидный шум Chromium/WebGL/D-Bus/STUN-блок прячем под «Подробный лог»
                    if _is_gui_noise(line):
                        self._js_log(line, "log-noise")
                        continue
                    self._js_log(line)

                    m = GATE_OK_RE.search(line)
                    if m:
                        found_trace = {"ip": m.group(1), "loc": m.group(2), "colo": m.group(3) or ""}
                        self._last_trace = found_trace
                        self._sys_info["vpn_service"] = "active"
                        if not announced:
                            announced = True
                            summary = self._build_completion_summary(kind, True, 0, found_trace, "")
                            self._eval(
                                "_onTaskEnd",
                                {"ok": True, "code": 0, "title": title, "kind": kind, "summary": summary, "trace": found_trace},
                            )
                            self._eval("_renderState", self._build_state_payload())

                    if "[GATE FAIL]" in line or "FATAL" in line:
                        last_err = line

                rc = proc.wait()
                if rc != 0 and not announced:
                    clean_err = re.sub(r"^\[GATE FAIL\]\s*", "", last_err or "").strip()
                    summary = clean_err or f"Не удалось запустить (код {rc}). Подробности в журнале ниже."
                    self._js_log(f"Ошибка: {title} (код {rc})", "log-err")
                    info = check_wsl_info(self._cfg.get("WSL_DISTRO", "ubuntu-claude"), self._cfg.get("WSL_DIR", ""))
                    info["wsl_checking"] = False
                    if clean_err and not info.get("vpn_error"):
                        info["vpn_error"] = clean_err
                    self._sync_sys_info(info)
                    self._eval("_renderState", self._build_state_payload())
                    self._eval(
                        "_onTaskEnd",
                        {"ok": False, "code": rc, "title": title, "kind": kind, "summary": summary, "trace": None},
                    )
            except Exception as e:
                self._js_log(f"Ошибка запуска {title}: {e}", "log-err")
                if not announced:
                    self._eval(
                        "_onTaskEnd",
                        {"ok": False, "code": -1, "title": title, "kind": kind, "summary": str(e), "trace": None},
                    )

        threading.Thread(target=worker, daemon=True).start()

    def run_desktop(self) -> None:
        ps = get_powershell_exe()
        self._launch_gui_app(
            "Запуск Claude Desktop (WSLg)",
            [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SRC_DIR / "start-claude.ps1")],
            kind="desktop",
        )

    def run_opera(self, url: str = "") -> None:
        self._cfg = load_env(ENV_FILE)
        cmd = ["wsl", "-d", self._cfg["WSL_DISTRO"], "-u", "root", "--", "/usr/local/bin/claude-gate.sh", "brave"]
        if url:
            cmd.append(url)
        self._launch_gui_app(
            "Проверка чистоты IP (cleanip.io в Brave)" if url else "Запуск Brave EN-US внутри claude-vpn",
            cmd,
            kind="cleanip" if url else "opera",
        )

    def run_cleanip(self) -> None:
        self.run_opera("https://cleanip.io/ru-RU")

    def run_files(self) -> None:
        self._cfg = load_env(ENV_FILE)
        distro = self._cfg["WSL_DISTRO"]
        cmd = ["wsl", "-d", distro, "-u", "root", "--", "/usr/local/bin/claude-gate.sh", "files"]
        self._launch_gui_app(
            "Запуск Проводника (pcmanfm) внутри claude-vpn",
            cmd,
            kind="files",
            pre_sync=[(SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", "755")],
        )

    def run_bash(self) -> None:
        self._cfg = load_env(ENV_FILE)
        distro = self._cfg["WSL_DISTRO"]
        # Без «;» в аргументах — иначе wt.exe воспринимает «;» как разделитель своих команд
        wsl_args = ["wsl.exe", "-d", distro, "-u", "root", "--", "/usr/local/bin/claude-gate.sh", "shell"]
        opened = False
        wt = shutil.which("wt")
        if wt:
            try:
                subprocess.Popen([wt, "new-tab", "--title", f"WSL {distro}", "-d", str(ROOT_DIR), *wsl_args])
                opened = True
            except Exception:
                opened = False
        if not opened:
            try:
                new_console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
                subprocess.Popen(wsl_args, cwd=str(ROOT_DIR), creationflags=new_console)
                opened = True
            except Exception as e:
                self._js_log(f"Не удалось открыть терминал: {e}", "log-err")
                return
        self._js_log(f"Открыт терминал Zsh/Bash внутри {distro} / claude-vpn", "log-info")

    def run_start_vpn(self) -> None:
        self._cfg = load_env(ENV_FILE)
        files = [
            (ENV_FILE, "/etc/claude-guard/config.env", "600"),
            (SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", "755"),
        ]
        self._run_bg(
            "Подключение VPN (Xray + sing-box)",
            self._wsl_bash_cmd("/usr/local/bin/claude-gate.sh start-vpn"),
            kind="vpn",
            refresh_after=True,
            pre_sync=files,
        )

    def run_status(self) -> None:
        self._cfg = load_env(ENV_FILE)
        files = [
            (SRC_DIR / "scripts" / "claude-gate.sh", "/usr/local/bin/claude-gate.sh", "755"),
        ]
        self._run_bg(
            "Проверка VPN, trace и лога мини-ТСПУ",
            self._wsl_bash_cmd("/usr/local/bin/claude-gate.sh status"),
            kind="status",
            refresh_after=True,
            pre_sync=files,
        )

    def stop_distro(self) -> None:
        self._cfg = load_env(ENV_FILE)
        distro = self._cfg["WSL_DISTRO"]
        self._last_trace = None
        self._last_geo = None
        self._run_bg(
            f"Остановка {distro}",
            ["wsl", "--terminate", distro],
            kind="stop",
            refresh_after=True,
        )

    def make_shortcuts(self, also_desktop: bool) -> None:
        ps = get_powershell_exe()
        cmd = [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SRC_DIR / "create-shortcuts.ps1")]
        if also_desktop:
            cmd.append("-AlsoDesktop")
        self._run_bg("Создание Windows-ярлыков (.lnk)", cmd, kind="shortcuts")

    def reset_id(self, with_opera: bool) -> None:
        self._cfg = load_env(ENV_FILE)
        distro = self._cfg["WSL_DISTRO"]
        args = "reset-id --with-opera" if with_opera else "reset-id"
        bash_cmd = f"/usr/local/bin/claude-gate.sh {args}"

        def worker() -> None:
            self._busy = True
            self._eval("_onTaskStart", {"title": "Очистка .claude и сброс machine-id", "kind": "reset", "steps": []})
            self._js_log("--- Очистка .claude и сброс machine-id ---", "log-info")
            try:
                sub_env = dict(os.environ)
                sub_env["WSL_UTF8"] = "1"
                r = subprocess.run(
                    ["wsl", "-d", distro, "-u", "root", "--", "bash", "-c", bash_cmd],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=sub_env,
                    creationflags=CREATE_NO_WINDOW,
                )
                for ln in (r.stdout + "\n" + r.stderr).splitlines():
                    if ln.strip():
                        self._js_log(ln)
                subprocess.run(["wsl", "--terminate", distro], creationflags=CREATE_NO_WINDOW, check=False)
                self._last_trace = None
                self._last_geo = None
                self._sys_info = check_wsl_info(distro, self._cfg.get("WSL_DIR", ""))
                self._sys_info["wsl_checking"] = False
                summary = f"Данные очищены, machine-id перегенерирован, дистрибутив {distro} перезапущен."
                self._js_log(summary, "log-ok")
                self._eval("_onTaskEnd", {"ok": True, "code": 0, "title": "Сброс ID", "kind": "reset", "summary": summary, "trace": None})
                self._notify("WSL Claude Guard", summary)
            except Exception as e:
                self._js_log(f"Ошибка сброса: {e}", "log-err")
                self._eval("_onTaskEnd", {"ok": False, "code": 1, "title": "Сброс ID", "kind": "reset", "summary": str(e), "trace": None})
            finally:
                self._busy = False
                self._eval("_renderState", self._build_state_payload())

        threading.Thread(target=worker, daemon=True).start()

    def quit_app(self) -> None:
        self._quitting = True
        if self._kbd_bridge:
            try:
                self._kbd_bridge.stop()
            except Exception:
                pass
        if self._tray:
            try:
                self._tray.stop()
            except Exception:
                pass
        if self._window:
            try:
                self._window.destroy()
            except Exception:
                pass


def build_tray_icon(backend: GuardBackend) -> pystray.Icon:
    if ICON_PNG.exists():
        img = Image.open(ICON_PNG).convert("RGBA").resize((64, 64), Image.LANCZOS)
    elif ICON_ICO.exists():
        img = Image.open(ICON_ICO).convert("RGBA").resize((64, 64), Image.LANCZOS)
    else:
        img = Image.new("RGBA", (64, 64), (217, 119, 87, 255))

    def _on_status(icon, item) -> None:
        backend.show_window()
        backend.run_status()

    menu = pystray.Menu(
        pystray.MenuItem("Открыть WSL Claude Guard", lambda i, it: backend.show_window(), default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Claude Desktop", lambda i, it: backend.run_desktop()),
        pystray.MenuItem("Brave EN-US", lambda i, it: backend.run_opera()),
        pystray.MenuItem("Чистота IP (CleanIP)", lambda i, it: backend.run_cleanip()),
        pystray.MenuItem("Проводник (pcmanfm)", lambda i, it: backend.run_files()),
        pystray.MenuItem("Терминал (claude-vpn)", lambda i, it: backend.run_bash()),
        pystray.MenuItem("Проверить статус VPN", _on_status),
        pystray.MenuItem("Остановить среду (WSL)", lambda i, it: backend.stop_distro()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Выход", lambda i, it: backend.quit_app()),
    )
    return pystray.Icon("wsl-claude-guard", img, APP_TITLE, menu)


def main() -> None:
    setup_win32_appid()
    backend = GuardBackend()
    start_hidden = backend._cfg.get("START_MINIMIZED") == "1" and ENV_FILE.exists()

    icon_url = build_small_icon_data_url(ICON_PNG)
    html_content = load_ui_html(UI_DIR, icon_url)
    window = webview.create_window(
        APP_TITLE,
        html=html_content,
        js_api=backend,
        width=1120,
        height=760,
        min_size=(940, 600),
        background_color="#202020",
        hidden=start_hidden,
    )
    backend._window = window

    def on_closing() -> bool:
        if backend._quitting:
            return True
        if backend._cfg.get("TRAY_ON_CLOSE", "1") == "1":
            window.hide()
            return False
        backend._quitting = True
        if backend._kbd_bridge:
            try:
                backend._kbd_bridge.stop()
            except Exception:
                pass
        if backend._tray:
            try:
                backend._tray.stop()
            except Exception:
                pass
        return True

    window.events.closing += on_closing

    def on_started() -> None:
        time.sleep(0.25)
        apply_win32_window_style(APP_TITLE, ICON_ICO)
        bridge = WslgWinSpaceBridge()
        backend._kbd_bridge = bridge
        bridge.start()
        tray = build_tray_icon(backend)
        backend._tray = tray
        threading.Thread(target=tray.run, daemon=True).start()

    webview.start(on_started, gui="edgechromium" if sys.platform == "win32" else None)


if __name__ == "__main__":
    main()
