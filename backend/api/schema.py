from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


SCHEMAS = {
    "protocols": [
        {"value": "vmess", "label": "VMess"},
        {"value": "vless", "label": "VLESS"},
        {"value": "trojan", "label": "Trojan"},
        {"value": "shadowsocks", "label": "Shadowsocks"},
    ],
    "networks": [
        {"value": "tcp", "label": "TCP"},
        {"value": "ws", "label": "WebSocket"},
        {"value": "grpc", "label": "gRPC"},
        {"value": "httpupgrade", "label": "HTTPUpgrade"},
        {"value": "xhttp", "label": "XHTTP"},
    ],
    "securities": [
        {"value": "none", "label": "None"},
        {"value": "tls", "label": "TLS"},
        {"value": "reality", "label": "REALITY"},
    ],
    "ssMethods": [
        "aes-128-gcm",
        "aes-256-gcm",
        "chacha20-ietf-poly1305",
        "chacha20-poly1305",
        "xchacha20-ietf-poly1305",
        "2022-blake3-aes-128-gcm",
        "2022-blake3-aes-256-gcm",
        "2022-blake3-chacha20-poly1305",
        "none",
    ],
    "vmessSecurities": ["auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"],
    "fingerprints": ["chrome", "firefox", "safari", "ios", "edge", "qq", "random", "randomized"],
    "alpnOptions": ["h2", "http/1.1", "h2,http/1.1"],
    "defaults": {
        "config": {
            "name": "",
            "protocol": "vless",
            "address": "",
            "port": 443,
            "settings": {"id": "", "encryption": "none", "flow": ""},
            "streamSettings": {
                "network": "tcp",
                "security": "none",
                "tlsSettings": {"serverName": "", "alpn": [], "fingerprint": "", "allowInsecure": False},
                "realitySettings": {"serverName": "", "publicKey": "", "shortId": "", "fingerprint": "chrome", "spiderX": "/"},
                "wsSettings": {"path": "/", "host": "", "headers": {}},
                "grpcSettings": {"serviceName": "", "multiMode": False, "authority": ""},
                "httpupgradeSettings": {"path": "/", "host": ""},
                "xhttpSettings": {"path": "/", "host": "", "mode": ""},
                "tcpSettings": {"headerType": "none"},
            },
            "mux": {"enabled": False, "concurrency": 8},
        },
        "options": {
            "connectivityUrl": "https://cp.cloudflare.com/generate_204",
            "downloadUrl": "https://speed.cloudflare.com/__down?bytes=10000000",
            "runs": 3,
            "timeoutSec": 30,
            "downloadMaxBytes": 20971520,
            "downloadMaxSeconds": 10,
            "includeUpload": False,
            "logLevel": "warning",
        },
    },
}


@router.get("/schemas")
async def get_schemas():
    return SCHEMAS
