#!/usr/bin/env python3
"""
Генератор конфигов для WSL Claude Guard:
  - Для vless:// -> родной Xray-core (/etc/xray/config.json, локальный SOCKS5 127.0.0.1:10899)
    + sing-box (/etc/sing-box/config.json, только TUN в netns claude-vpn, DoH/DoT DNS и L7 мини-ТСПУ).
    Это гарантирует 100% совместимость с Xray-core v26+ (Reality, Vision, xHTTP, X25519MLKEM768).
  - Для hysteria2:// -> sing-box напрямую (probe SOCKS5 127.0.0.1:10899 + TUN).
Всегда использует IPv4 сервера и strategy: ipv4_only.
"""
import json
import os
import socket
import sys
from urllib.parse import parse_qs, unquote, urlparse


def load_env(path: str) -> dict:
    env = {}
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def resolve_ipv4(host: str) -> str:
    try:
        socket.inet_aton(host)
        return host
    except OSError:
        pass
    infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    if not infos:
        raise RuntimeError(f"Не удалось получить IPv4 для {host}")
    return infos[0][4][0]


def parse_dns_server(dns_str: str) -> dict:
    """Парсит DNS_SERVER в формат sing-box 1.12+/1.14+ (DoH/DoT/UDP строго через proxy)."""
    raw = (dns_str or "https://8.8.8.8/dns-query").strip()
    if "://" not in raw:
        raw = f"udp://{raw}"

    u = urlparse(raw)
    scheme = u.scheme.lower()
    host = u.hostname or "8.8.8.8"

    if scheme in ("https", "doh", "tcp+https"):
        return {
            "type": "https",
            "tag": "remote-dns",
            "server": host,
            "server_port": u.port or 443,
            "path": u.path or "/dns-query",
            "detour": "proxy",
        }
    if scheme in ("tls", "dot"):
        return {
            "type": "tls",
            "tag": "remote-dns",
            "server": host,
            "server_port": u.port or 853,
            "detour": "proxy",
        }
    if scheme == "tcp":
        return {
            "type": "tcp",
            "tag": "remote-dns",
            "server": host,
            "server_port": u.port or 53,
            "detour": "proxy",
        }
    return {
        "type": "udp",
        "tag": "remote-dns",
        "server": host,
        "server_port": u.port or 53,
        "detour": "proxy",
    }


def build_xray_vless_config(uri: str, override_ip: str = "") -> tuple[dict, str]:
    u = urlparse(uri)
    qs = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}

    orig_host = u.hostname
    if not orig_host:
        raise ValueError("В VPN_URI не указан хост сервера")
    port = u.port or 443
    server_ip = override_ip.strip() if override_ip.strip() else resolve_ipv4(orig_host)

    uuid = unquote(u.username or "")
    if not uuid:
        raise ValueError("В vless:// не указан UUID")

    user_obj = {
        "id": uuid,
        "encryption": qs.get("encryption") or "none",
    }
    if qs.get("flow"):
        user_obj["flow"] = qs["flow"]

    net_type = qs.get("type", "tcp").lower()
    if net_type == "raw":
        net_type = "tcp"

    stream: dict = {
        "network": net_type,
        "sockopt": {"domainStrategy": "UseIPv4"},
    }

    security = qs.get("security", "none").lower()
    sni = qs.get("sni") or orig_host
    fp = qs.get("fp") or "chrome"

    if security == "reality":
        stream["security"] = "reality"
        stream["realitySettings"] = {
            "serverName": sni,
            "fingerprint": fp,
            "publicKey": qs.get("pbk", ""),
            "shortId": qs.get("sid", ""),
            "spiderX": unquote(qs.get("spx", "/")),
        }
    elif security == "tls":
        stream["security"] = "tls"
        tls_settings: dict = {
            "serverName": sni,
            "fingerprint": fp,
            "allowInsecure": qs.get("allowInsecure") in ("1", "true"),
        }
        if qs.get("alpn"):
            tls_settings["alpn"] = [x.strip() for x in qs["alpn"].split(",") if x.strip()]
        stream["tlsSettings"] = tls_settings
    else:
        stream["security"] = "none"

    if net_type == "ws":
        ws_cfg: dict = {"path": unquote(qs.get("path", "/"))}
        if qs.get("host"):
            ws_cfg["headers"] = {"Host": qs["host"]}
        stream["wsSettings"] = ws_cfg
    elif net_type == "grpc":
        stream["grpcSettings"] = {
            "serviceName": unquote(qs.get("serviceName", "")),
            "multiMode": qs.get("mode") == "multi",
        }
    elif net_type == "xhttp":
        xhttp_cfg: dict = {"path": unquote(qs.get("path", "/"))}
        if qs.get("host"):
            xhttp_cfg["host"] = qs["host"]
        if qs.get("mode"):
            xhttp_cfg["mode"] = qs["mode"]
        stream["xhttpSettings"] = xhttp_cfg
    elif net_type == "httpupgrade":
        hu_cfg: dict = {"path": unquote(qs.get("path", "/"))}
        if qs.get("host"):
            hu_cfg["host"] = qs["host"]
        stream["httpupgradeSettings"] = hu_cfg

    xray_cfg = {
        "log": {
            "loglevel": "warning",
        },
        "inbounds": [
            {
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "port": 10899,
                "protocol": "socks",
                "settings": {
                    "auth": "noauth",
                    "udp": True,
                },
                # Не включаем destOverride: иначе Xray подменяет реальный IP сайтов с Cloudflare ECH
                # (например cleanip.io) на внешний SNI cloudflare-ech.com -> Cloudflare Error 1034!
                "sniffing": {
                    "enabled": False,
                },
            }
        ],
        "outbounds": [
            {
                "tag": "proxy",
                "protocol": "vless",
                "settings": {
                    "vnext": [
                        {
                            "address": server_ip,
                            "port": port,
                            "users": [user_obj],
                        }
                    ]
                },
                "streamSettings": stream,
            }
        ],
    }

    return xray_cfg, server_ip


def build_hysteria2_outbound(uri: str, override_ip: str = "") -> tuple[dict, str]:
    u = urlparse(uri)
    qs = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
    orig_host = u.hostname
    if not orig_host:
        raise ValueError("В VPN_URI не указан хост сервера")
    port = u.port or 443
    server_ip = override_ip.strip() if override_ip.strip() else resolve_ipv4(orig_host)

    password = unquote(u.username or "")
    sni = qs.get("sni") or orig_host
    outbound: dict = {
        "type": "hysteria2",
        "tag": "proxy",
        "server": server_ip,
        "server_port": port,
        "password": password,
        "tls": {
            "enabled": True,
            "server_name": sni,
            "insecure": qs.get("insecure") in ("1", "true"),
        },
    }
    if qs.get("obfs") == "salamander" and qs.get("obfs-password"):
        outbound["obfs"] = {
            "type": "salamander",
            "password": qs["obfs-password"],
        }
    return outbound, server_ip


def build_singbox_config(env: dict, use_xray: bool, direct_outbound: dict | None = None) -> dict:
    traffic_mode = env.get("TRAFFIC_MODE", "all_vpn").lower()
    dns_server_cfg = parse_dns_server(env.get("DNS_SERVER", "https://8.8.8.8/dns-query"))

    route_rules = [
        {"action": "sniff"},
        {"protocol": "dns", "action": "hijack-dns"},
        {"ip_version": 6, "action": "reject"},
        {"port": [3478, 3479, 5349, 19302, 19303, 19304, 19305], "action": "reject"},
        {"domain_suffix": [".ru", ".xn--p1ai", ".su", ".by"], "action": "reject"},
    ]

    if traffic_mode == "strict":
        allow_domains = [
            "claude.ai",
            "claude.com",
            "anthropic.com",
            "claudeusercontent.com",
            "statsigapi.net",
            "sentry.io",
            "cloudflare.com",
            "challenges.cloudflare.com",
            "hcaptcha.com",
            "accounts.google.com",
            "googleapis.com",
            "gstatic.com",
            "github.com",
            "githubusercontent.com",
            "npmjs.org",
            "registry.npmjs.org",
            "pypi.org",
            "files.pythonhosted.org",
            "ipinfo.io",
            "ipapi.co",
        ]
        route_rules.append({"domain_suffix": allow_domains, "outbound": "proxy"})
        route_rules.append({"action": "reject"})

    inbounds = []
    if not use_xray:
        inbounds.append(
            {
                "type": "socks",
                "tag": "probe-in",
                "listen": "127.0.0.1",
                "listen_port": 10899,
            }
        )

    inbounds.append(
        {
            "type": "tun",
            "tag": "tun-in",
            "interface_name": "tun-claude",
            "address": ["172.19.0.1/30"],
            "mtu": 1400,
            "auto_route": False,
            "strict_route": False,
            "stack": "gvisor",
        }
    )

    if use_xray:
        proxy_outbound = {
            "type": "socks",
            "tag": "proxy",
            "server": "127.0.0.1",
            "server_port": 10899,
            "version": "5",
        }
    else:
        assert direct_outbound is not None
        proxy_outbound = direct_outbound

    return {
        "log": {
            "level": "info",
            "output": "/var/log/claude-guard/sing-box.log",
            "timestamp": True,
        },
        "dns": {
            "servers": [dns_server_cfg],
            # Отвечаем пустым NOERROR на HTTPS/SVCB-записи: отключает ECH (cloudflare-ech.com),
            # из-за которого серверный/клиентский sniffing VPN даёт Cloudflare Error 1034.
            "rules": [
                {"query_type": ["HTTPS", "SVCB"], "action": "predefined", "rcode": "NOERROR"},
            ],
            "strategy": "ipv4_only",
            "disable_cache": False,
        },
        "inbounds": inbounds,
        "outbounds": [proxy_outbound],
        "route": {
            "rules": route_rules,
            "final": "proxy",
            "auto_detect_interface": False,
        },
    }


def main():
    env_path = sys.argv[1] if len(sys.argv) > 1 else "/etc/claude-guard/config.env"
    sb_out = sys.argv[2] if len(sys.argv) > 2 else "/etc/sing-box/config.json"
    xray_out = "/etc/xray/config.json"
    mode_file = "/etc/claude-guard/transport.mode"

    env = load_env(env_path)
    vpn_uri = env.get("VPN_URI", "").strip()
    if not vpn_uri or "REPLACE_" in vpn_uri:
        raise ValueError("Заполните VPN_URI в .env перед запуском")

    scheme = urlparse(vpn_uri).scheme.lower()
    override_ip = env.get("VPN_SERVER_IP", "")

    if scheme == "vless":
        xray_cfg, server_ip = build_xray_vless_config(vpn_uri, override_ip)
        os.makedirs(os.path.dirname(xray_out), exist_ok=True)
        with open(xray_out, "w", encoding="utf-8") as fh:
            json.dump(xray_cfg, fh, indent=2, ensure_ascii=False)
        os.chmod(xray_out, 0o600)

        sb_cfg = build_singbox_config(env, use_xray=True)
        transport_mode = "xray"
    elif scheme in ("hysteria2", "hy2"):
        if os.path.exists(xray_out):
            os.remove(xray_out)
        hy2_out, server_ip = build_hysteria2_outbound(vpn_uri, override_ip)
        sb_cfg = build_singbox_config(env, use_xray=False, direct_outbound=hy2_out)
        transport_mode = "singbox"
    else:
        raise ValueError(f"Неподдерживаемая схема VPN_URI: {scheme} (поддерживаются vless:// и hysteria2://)")

    os.makedirs(os.path.dirname(sb_out), exist_ok=True)
    with open(sb_out, "w", encoding="utf-8") as fh:
        json.dump(sb_cfg, fh, indent=2, ensure_ascii=False)
    os.chmod(sb_out, 0o600)

    os.makedirs(os.path.dirname(mode_file), exist_ok=True)
    with open(mode_file, "w", encoding="utf-8") as fh:
        fh.write(transport_mode + "\n")

    print(
        f"OK: configs written (engine={transport_mode}, server IPv4={server_ip}, "
        f"dns={env.get('DNS_SERVER', 'https://8.8.8.8/dns-query')}, mode={env.get('TRAFFIC_MODE', 'all_vpn')})"
    )


if __name__ == "__main__":
    main()
