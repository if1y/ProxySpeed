from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from .models import NodeConfig

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$"
)
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)(?!-)([A-Za-z0-9-]{1,63}\.)*[A-Za-z0-9-]{1,63}$")
HOST_PORT_SAFE_RE = re.compile(r"^[A-Za-z0-9_.:\-\[\]]+$")

SS_METHODS = {
    "aes-128-gcm",
    "aes-256-gcm",
    "chacha20-ietf-poly1305",
    "chacha20-poly1305",
    "xchacha20-ietf-poly1305",
    "2022-blake3-aes-128-gcm",
    "2022-blake3-aes-256-gcm",
    "2022-blake3-chacha20-poly1305",
    "none",
    "plain",
}

VMESS_SECURITIES = {"auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero", ""}


def _is_ip_literal(host: str) -> bool:
    # simple IPv4/IPv6 literal check (not exhaustive but safe enough for validation)
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        parts = host.split(".")
        return all(0 <= int(p) <= 255 for p in parts)
    # IPv6 rough check
    if ":" in host and re.fullmatch(r"[0-9a-fA-F:]+", host):
        return True
    return False


def validate_address(host: str) -> list[str]:
    errors: list[str] = []
    if not host:
        return ["address is required"]
    if not HOST_PORT_SAFE_RE.match(host):
        errors.append("address contains invalid characters")
        return errors
    if not (_is_ip_literal(host) or DOMAIN_RE.match(host)):
        errors.append("address must be a valid domain or IP")
    return errors


def validate_http_url(url: str, field_name: str) -> list[str]:
    errors: list[str] = []
    try:
        p = urlparse(url)
    except Exception:
        return [f"{field_name} is not a valid URL"]
    if p.scheme not in {"http", "https"}:
        errors.append(f"{field_name} must use http or https")
    if not p.netloc:
        errors.append(f"{field_name} must include a host")
    if p.username or p.password:
        errors.append(f"{field_name} must not contain credentials")
    return errors


def normalize_and_validate_config(config: NodeConfig) -> tuple[NodeConfig, list[str], list[str]]:
    """Return (normalized_config, errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []

    data = config.model_dump()
    data["name"] = (data.get("name") or "").strip()
    data["address"] = (data.get("address") or "").strip()

    errors.extend(validate_address(data["address"]))

    proto = data["protocol"]
    settings = data.get("settings") or {}
    stream = data.get("streamSettings") or {}

    # Protocol-specific validation
    if proto == "vmess":
        uid = str(settings.get("id", "")).strip()
        if not UUID_RE.match(uid):
            errors.append("vmess.settings.id must be a valid UUID")
        aid = settings.get("alterId", 0)
        try:
            aid_int = int(aid)
            if aid_int < 0 or aid_int > 65535:
                errors.append("vmess.settings.alterId must be between 0 and 65535")
            settings["alterId"] = aid_int
        except Exception:
            errors.append("vmess.settings.alterId must be an integer")
        sec = str(settings.get("security", "auto") or "auto")
        if sec not in VMESS_SECURITIES:
            warnings.append(f"vmess.settings.security '{sec}' is uncommon; using as-is")
        settings["security"] = sec
        settings["id"] = uid

    elif proto == "vless":
        uid = str(settings.get("id", "")).strip()
        if not UUID_RE.match(uid):
            errors.append("vless.settings.id must be a valid UUID")
        settings["id"] = uid
        enc = str(settings.get("encryption", "none") or "none")
        if enc != "none":
            warnings.append("vless.settings.encryption is usually 'none'; using provided value")
        settings["encryption"] = enc
        flow = str(settings.get("flow", "") or "").strip()
        settings["flow"] = flow
        if flow and stream.get("security") not in {"tls", "reality"}:
            warnings.append("vless flow is set but security is not tls/reality; flow may not work")

    elif proto == "trojan":
        password = str(settings.get("password", ""))
        if not password:
            errors.append("trojan.settings.password is required")
        if any(ch.isspace() for ch in password):
            warnings.append("trojan password contains whitespace; make sure this is intended")
        settings["password"] = password

    elif proto == "shadowsocks":
        method = str(settings.get("method", "")).strip()
        password = str(settings.get("password", ""))
        if not method:
            errors.append("shadowsocks.settings.method is required")
        elif method not in SS_METHODS:
            warnings.append(f"shadowsocks method '{method}' is not in common list; using as-is")
        if not password:
            errors.append("shadowsocks.settings.password is required")
        settings["method"] = method
        settings["password"] = password
        if "uot" in settings:
            settings["uot"] = bool(settings["uot"])

    else:
        errors.append(f"unsupported protocol: {proto}")

    # Stream settings validation
    network = stream.get("network", "tcp")
    security = stream.get("security", "none")
    if network not in {"tcp", "ws", "grpc", "httpupgrade", "xhttp"}:
        errors.append(f"unsupported network: {network}")
    if security not in {"none", "tls", "reality"}:
        errors.append(f"unsupported security: {security}")

    tls = stream.get("tlsSettings") or {}
    reality = stream.get("realitySettings") or {}

    if security == "tls":
        sni = str(tls.get("serverName") or "").strip()
        if sni and not (_is_ip_literal(sni) or DOMAIN_RE.match(sni)):
            errors.append("tlsSettings.serverName must be a valid domain or IP")
        tls["serverName"] = sni or None
        fp = str(tls.get("fingerprint") or "").strip()
        tls["fingerprint"] = fp or None
        alpn = tls.get("alpn") or []
        if isinstance(alpn, str):
            alpn = [s.strip() for s in alpn.split(",") if s.strip()]
        tls["alpn"] = [str(x).strip() for x in alpn if str(x).strip()]
        tls["allowInsecure"] = bool(tls.get("allowInsecure", False))
        if tls["allowInsecure"]:
            warnings.append("TLS allowInsecure is enabled; this is unsafe")

    if security == "reality":
        if proto not in {"vless", "trojan"}:
            warnings.append("REALITY is typically used with VLESS/Trojan; compatibility depends on xray-core")
        pbk = str(reality.get("publicKey") or "").strip()
        sni = str(reality.get("serverName") or "").strip()
        if not pbk:
            errors.append("realitySettings.publicKey is required when security=reality")
        if not sni:
            errors.append("realitySettings.serverName is required when security=reality")
        if sni and not (_is_ip_literal(sni) or DOMAIN_RE.match(sni)):
            errors.append("realitySettings.serverName must be a valid domain or IP")
        reality["publicKey"] = pbk or None
        reality["serverName"] = sni or None
        reality["shortId"] = str(reality.get("shortId") or "")
        reality["fingerprint"] = str(reality.get("fingerprint") or "chrome").strip() or "chrome"
        reality["spiderX"] = str(reality.get("spiderX") or "/")

    # Network-specific normalization
    if network == "ws":
        ws = stream.get("wsSettings") or {}
        path = str(ws.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        ws["path"] = path
        host = str(ws.get("host") or "").strip()
        ws["host"] = host or None
        headers = ws.get("headers") or {}
        if not isinstance(headers, dict):
            warnings.append("wsSettings.headers must be an object; ignored")
            headers = {}
        ws["headers"] = {str(k): str(v) for k, v in headers.items()}
        if ws["host"] and "Host" not in ws["headers"]:
            ws["headers"]["Host"] = ws["host"]
        stream["wsSettings"] = ws

    if network == "grpc":
        grpc = stream.get("grpcSettings") or {}
        grpc["serviceName"] = str(grpc.get("serviceName") or "").strip()
        grpc["multiMode"] = bool(grpc.get("multiMode", False))
        authority = str(grpc.get("authority") or "").strip()
        grpc["authority"] = authority or None
        if not grpc["serviceName"]:
            warnings.append("grpcSettings.serviceName is empty; connection may fail depending on server config")
        stream["grpcSettings"] = grpc

    if network == "httpupgrade":
        hu = stream.get("httpupgradeSettings") or {}
        path = str(hu.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        hu["path"] = path
        host = str(hu.get("host") or "").strip()
        hu["host"] = host or None
        stream["httpupgradeSettings"] = hu

    if network == "xhttp":
        xh = stream.get("xhttpSettings") or {}
        path = str(xh.get("path") or "/")
        if not path.startswith("/"):
            path = "/" + path
        xh["path"] = path
        host = str(xh.get("host") or "").strip()
        xh["host"] = host or None
        mode = str(xh.get("mode") or "").strip()
        xh["mode"] = mode or None
        stream["xhttpSettings"] = xh

    # mux
    mux = data.get("mux") or {}
    mux["enabled"] = bool(mux.get("enabled", False))
    try:
        mux["concurrency"] = max(1, min(16, int(mux.get("concurrency", 8))))
    except Exception:
        mux["concurrency"] = 8
        warnings.append("mux.concurrency invalid; reset to 8")

    data["settings"] = settings
    data["streamSettings"] = stream
    data["mux"] = mux

    normalized = NodeConfig.model_validate(data)
    return normalized, errors, warnings


def validate_test_options(options: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in ("connectivityUrl", "downloadUrl"):
        url = str(options.get(field) or "")
        errors.extend(validate_http_url(url, field))
    runs = options.get("runs", 3)
    try:
        runs_i = int(runs)
        if runs_i < 1 or runs_i > 20:
            errors.append("runs must be between 1 and 20")
    except Exception:
        errors.append("runs must be an integer")
    timeout = options.get("timeoutSec", 300)
    try:
        t = int(timeout)
        if t < 5 or t > 3600:
            errors.append("timeoutSec must be between 5 and 3600")
    except Exception:
        errors.append("timeoutSec must be an integer")
    return errors
