from __future__ import annotations

from typing import Any

from .models import NodeConfig


def _build_tls_settings(cfg: NodeConfig) -> dict[str, Any]:
    tls = cfg.streamSettings.tlsSettings
    out: dict[str, Any] = {}
    if tls.serverName:
        out["serverName"] = tls.serverName
    if tls.alpn:
        out["alpn"] = tls.alpn
    if tls.fingerprint:
        out["fingerprint"] = tls.fingerprint
    if tls.allowInsecure:
        out["allowInsecure"] = True
    return out


def _build_reality_settings(cfg: NodeConfig) -> dict[str, Any]:
    r = cfg.streamSettings.realitySettings
    out: dict[str, Any] = {
        "show": False,
        "fingerprint": r.fingerprint or "chrome",
        "serverName": r.serverName or "",
        "publicKey": r.publicKey or "",
        "shortId": r.shortId or "",
        "spiderX": r.spiderX or "/",
    }
    return out


def _build_stream_settings(cfg: NodeConfig) -> dict[str, Any]:
    s = cfg.streamSettings
    stream: dict[str, Any] = {
        "network": s.network,
        "security": s.security,
    }

    if s.network == "ws":
        ws: dict[str, Any] = {"path": s.wsSettings.path or "/"}
        headers = dict(s.wsSettings.headers or {})
        if s.wsSettings.host:
            headers.setdefault("Host", s.wsSettings.host)
        if headers:
            ws["headers"] = headers
        stream["wsSettings"] = ws

    elif s.network == "grpc":
        grpc: dict[str, Any] = {"serviceName": s.grpcSettings.serviceName}
        if s.grpcSettings.multiMode:
            grpc["multiMode"] = True
        if s.grpcSettings.authority:
            grpc["authority"] = s.grpcSettings.authority
        stream["grpcSettings"] = grpc

    elif s.network == "httpupgrade":
        hu: dict[str, Any] = {"path": s.httpupgradeSettings.path or "/"}
        if s.httpupgradeSettings.host:
            hu["host"] = s.httpupgradeSettings.host
        stream["httpupgradeSettings"] = hu

    elif s.network == "xhttp":
        xh: dict[str, Any] = {"path": s.xhttpSettings.path or "/"}
        if s.xhttpSettings.host:
            xh["host"] = s.xhttpSettings.host
        if s.xhttpSettings.mode:
            xh["mode"] = s.xhttpSettings.mode
        stream["xhttpSettings"] = xh

    elif s.network == "tcp":
        if s.tcpSettings.headerType and s.tcpSettings.headerType != "none":
            stream["tcpSettings"] = {"headerSettings": {"type": s.tcpSettings.headerType}}

    if s.security == "tls":
        stream["tlsSettings"] = _build_tls_settings(cfg)
    elif s.security == "reality":
        stream["realitySettings"] = _build_reality_settings(cfg)

    return stream


def _build_outbound(cfg: NodeConfig) -> dict[str, Any]:
    p = cfg.protocol
    s = cfg.settings

    if p == "vmess":
        user: dict[str, Any] = {
            "id": s["id"],
            "alterId": int(s.get("alterId", 0)),
            "security": s.get("security") or "auto",
        }
        outbound = {
            "tag": "proxy",
            "protocol": "vmess",
            "settings": {"vnext": [{"address": cfg.address, "port": cfg.port, "users": [user]}]},
        }

    elif p == "vless":
        user = {
            "id": s["id"],
            "encryption": s.get("encryption") or "none",
        }
        flow = (s.get("flow") or "").strip()
        if flow:
            user["flow"] = flow
        outbound = {
            "tag": "proxy",
            "protocol": "vless",
            "settings": {"vnext": [{"address": cfg.address, "port": cfg.port, "users": [user]}]},
        }

    elif p == "trojan":
        server: dict[str, Any] = {
            "address": cfg.address,
            "port": cfg.port,
            "password": s["password"],
        }
        outbound = {
            "tag": "proxy",
            "protocol": "trojan",
            "settings": {"servers": [server]},
        }

    elif p == "shadowsocks":
        server = {
            "address": cfg.address,
            "port": cfg.port,
            "method": s["method"],
            "password": s["password"],
        }
        if bool(s.get("uot", False)):
            server["uot"] = True
        outbound = {
            "tag": "proxy",
            "protocol": "shadowsocks",
            "settings": {"servers": [server]},
        }
    else:
        raise ValueError(f"Unsupported protocol: {p}")

    outbound["streamSettings"] = _build_stream_settings(cfg)

    if cfg.mux.enabled:
        outbound["mux"] = {"enabled": True, "concurrency": int(cfg.mux.concurrency or 8)}

    return outbound


def build_xray_config(cfg: NodeConfig, inbound_port: int, log_level: str = "warning") -> dict[str, Any]:
    """Build a minimal xray config for a single temporary test."""
    log_level = (log_level or "warning").lower()
    if log_level not in {"debug", "info", "warning", "error", "none"}:
        log_level = "warning"

    config: dict[str, Any] = {
        "log": {"loglevel": log_level},
        "inbounds": [
            {
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "port": inbound_port,
                "protocol": "socks",
                "settings": {"udp": False, "auth": "noauth"},
                "sniffing": {"enabled": False},
            }
        ],
        "outbounds": [
            _build_outbound(cfg),
            {"tag": "direct", "protocol": "freedom", "settings": {}},
            {"tag": "block", "protocol": "blackhole", "settings": {}},
        ],
        "routing": {
            "domainStrategy": "AsIs",
            "rules": [],
        },
    }
    return config


def redact_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a deep-copied config with common secrets masked (for preview/debug)."""
    import copy

    redacted = copy.deepcopy(config)
    sensitive_keys = {
        "id",
        "password",
        "publicKey",
        "shortId",
        "privateKey",
        "seed",
        "secretKey",
    }

    def _walk(obj: Any) -> Any:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in sensitive_keys and isinstance(v, str) and v:
                    if len(v) <= 6:
                        out[k] = "***"
                    else:
                        out[k] = v[:3] + "***" + v[-3:]
                else:
                    out[k] = _walk(v)
            return out
        if isinstance(obj, list):
            return [_walk(x) for x in obj]
        return obj

    return _walk(redacted)
