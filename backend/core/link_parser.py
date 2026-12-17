from __future__ import annotations

import base64
import json
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .models import NodeConfig
from .validators import normalize_and_validate_config


class LinkParseError(ValueError):
    pass


def _b64decode_to_bytes(s: str) -> bytes:
    s = s.strip().replace("-", "+").replace("_", "/")
    pad = (-len(s)) % 4
    s = s + ("=" * pad)
    return base64.b64decode(s)


def _b64decode_text(s: str) -> str:
    return _b64decode_to_bytes(s).decode("utf-8", errors="strict")


def _first(qs: dict[str, list[str]], *keys: str, default: str = "") -> str:
    for k in keys:
        if k in qs and qs[k]:
            return qs[k][0]
    return default


def _parse_boolish(v: str | None) -> bool:
    if v is None:
        return False
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def _normalize_network(net: str) -> str:
    net = (net or "tcp").lower()
    aliases = {
        "tcp": "tcp",
        "ws": "ws",
        "websocket": "ws",
        "grpc": "grpc",
        "gun": "grpc",
        "h2": "httpupgrade",  # some links are ambiguous; best-effort
        "httpupgrade": "httpupgrade",
        "xhttp": "xhttp",
        "splithttp": "xhttp",
    }
    return aliases.get(net, net)


def _normalize_security(sec: str) -> str:
    sec = (sec or "none").lower()
    if sec in {"", "none", "0", "false"}:
        return "none"
    if sec == "tls":
        return "tls"
    if sec == "reality":
        return "reality"
    return sec


def _build_stream_from_query(qs: dict[str, list[str]], *, sni_default: str = "") -> dict[str, Any]:
    network = _normalize_network(_first(qs, "type", "net", "network", default="tcp"))
    security = _normalize_security(_first(qs, "security", "tls", default="none"))
    # some vmess links use tls="tls"
    if _first(qs, "tls", default="").lower() == "tls" and security == "none":
        security = "tls"

    sni = _first(qs, "sni", "peer", "servername", "host", default=sni_default)
    fp = _first(qs, "fp", "fingerprint", default="")
    alpn = _first(qs, "alpn", default="")
    allow_insecure = _parse_boolish(_first(qs, "allowInsecure", "allow_insecure", "insecure", default=""))

    path = unquote(_first(qs, "path", "serviceName", default="/") or "/")
    host = unquote(_first(qs, "host", default=""))
    mode = _first(qs, "mode", default="")

    stream: dict[str, Any] = {
        "network": network,
        "security": security,
        "tlsSettings": {
            "serverName": sni or "",
            "alpn": [x.strip() for x in alpn.split(",") if x.strip()] if alpn else [],
            "fingerprint": fp or "",
            "allowInsecure": allow_insecure,
        },
        "realitySettings": {
            "serverName": _first(qs, "sni", "servername", default=sni_default) or "",
            "publicKey": _first(qs, "pbk", "publicKey", default=""),
            "shortId": _first(qs, "sid", "shortId", default=""),
            "fingerprint": fp or "chrome",
            "spiderX": _first(qs, "spx", "spiderX", default="/") or "/",
        },
        "wsSettings": {"path": path or "/", "host": host or "", "headers": {}},
        "grpcSettings": {
            "serviceName": _first(qs, "serviceName", "path", default="") or "",
            "multiMode": _parse_boolish(_first(qs, "mode", default="")) if _first(qs, "mode", default="").lower() in {"multi", "true", "1"} else False,
            "authority": _first(qs, "authority", default="") or "",
        },
        "httpupgradeSettings": {"path": path or "/", "host": host or ""},
        "xhttpSettings": {"path": path or "/", "host": host or "", "mode": mode or ""},
        "tcpSettings": {"headerType": _first(qs, "headerType", default="none") or "none"},
    }
    if stream["wsSettings"]["host"]:
        stream["wsSettings"]["headers"] = {"Host": stream["wsSettings"]["host"]}
    return stream


def parse_vmess(link: str) -> tuple[NodeConfig, list[str]]:
    warnings: list[str] = []
    raw = link[len("vmess://") :].strip()
    if not raw:
        raise LinkParseError("vmess link is empty")
    try:
        decoded = _b64decode_text(raw)
        obj = json.loads(decoded)
    except Exception as e:
        raise LinkParseError(f"invalid vmess base64/json: {e}") from e

    if not isinstance(obj, dict):
        raise LinkParseError("vmess payload must be a JSON object")

    name = str(obj.get("ps") or obj.get("name") or "")
    address = str(obj.get("add") or obj.get("address") or obj.get("host") or "").strip()
    port = int(obj.get("port") or 0)
    uuid = str(obj.get("id") or "").strip()
    aid = obj.get("aid", obj.get("alterId", 0))
    security = str(obj.get("scy") or obj.get("security") or "auto")
    net = str(obj.get("net") or "tcp")
    tls = str(obj.get("tls") or "")
    sni = str(obj.get("sni") or obj.get("host") or "")
    path = str(obj.get("path") or "/")
    host = str(obj.get("host") or "")
    alpn = str(obj.get("alpn") or "")
    fp = str(obj.get("fp") or "")

    # Build a query-like mapping for stream normalization
    qs = {
        "type": [net],
        "security": ["tls" if tls == "tls" else "none"],
        "sni": [sni] if sni else [],
        "path": [path] if path else [],
        "host": [host] if host else [],
        "alpn": [alpn] if alpn else [],
        "fp": [fp] if fp else [],
        "headerType": [str(obj.get("type") or "none")],
    }
    stream = _build_stream_from_query(qs, sni_default=address)

    config = NodeConfig.model_validate(
        {
            "name": name,
            "protocol": "vmess",
            "address": address,
            "port": port,
            "settings": {"id": uuid, "alterId": aid, "security": security},
            "streamSettings": stream,
        }
    )
    config, errors, norm_warnings = normalize_and_validate_config(config)
    warnings.extend(norm_warnings)
    if errors:
        raise LinkParseError("; ".join(errors))
    return config, warnings


def _parse_standard_url(link: str, default_port: int | None = None) -> tuple[urlparse, dict[str, list[str]], str]:
    # Allow vmess/vless/trojan/ss schemes
    try:
        u = urlparse(link)
    except Exception as e:
        raise LinkParseError(f"invalid URL: {e}") from e
    if not u.scheme:
        raise LinkParseError("missing scheme")
    if not u.hostname:
        raise LinkParseError("missing host")
    qs = parse_qs(u.query, keep_blank_values=True)
    name = unquote(u.fragment or "")
    if u.port is None and default_port is None:
        raise LinkParseError("missing port")
    return u, qs, name


def parse_vless(link: str) -> tuple[NodeConfig, list[str]]:
    warnings: list[str] = []
    u, qs, name = _parse_standard_url(link)
    uuid = unquote(u.username or "").strip()
    if not uuid:
        raise LinkParseError("vless uuid is missing")
    address = u.hostname or ""
    port = int(u.port or 443)
    flow = _first(qs, "flow", default="")
    encryption = _first(qs, "encryption", default="none") or "none"
    stream = _build_stream_from_query(qs, sni_default=address)

    config = NodeConfig.model_validate(
        {
            "name": name,
            "protocol": "vless",
            "address": address,
            "port": port,
            "settings": {"id": uuid, "encryption": encryption, "flow": flow},
            "streamSettings": stream,
        }
    )
    config, errors, norm_warnings = normalize_and_validate_config(config)
    warnings.extend(norm_warnings)
    if errors:
        raise LinkParseError("; ".join(errors))
    return config, warnings


def parse_trojan(link: str) -> tuple[NodeConfig, list[str]]:
    warnings: list[str] = []
    u, qs, name = _parse_standard_url(link)
    password = unquote(u.username or "")
    if not password:
        raise LinkParseError("trojan password is missing")
    address = u.hostname or ""
    port = int(u.port or 443)
    stream = _build_stream_from_query(qs, sni_default=address)
    # trojan links commonly imply tls
    if stream.get("security") == "none":
        stream["security"] = "tls"
        if not stream.get("tlsSettings", {}).get("serverName"):
            stream.setdefault("tlsSettings", {})["serverName"] = address

    config = NodeConfig.model_validate(
        {
            "name": name,
            "protocol": "trojan",
            "address": address,
            "port": port,
            "settings": {"password": password},
            "streamSettings": stream,
        }
    )
    config, errors, norm_warnings = normalize_and_validate_config(config)
    warnings.extend(norm_warnings)
    if errors:
        raise LinkParseError("; ".join(errors))
    return config, warnings


def _parse_ss_userinfo(userinfo: str) -> tuple[str, str]:
    # userinfo may be base64(method:password) or method:password
    userinfo = unquote(userinfo)
    if ":" in userinfo:
        method, password = userinfo.split(":", 1)
        return method, password
    # try base64 decode
    try:
        decoded = _b64decode_text(userinfo)
    except Exception as e:
        raise LinkParseError(f"invalid ss userinfo encoding: {e}") from e
    if ":" not in decoded:
        raise LinkParseError("invalid ss credentials format")
    method, password = decoded.split(":", 1)
    return method, password


def parse_ss(link: str) -> tuple[NodeConfig, list[str]]:
    warnings: list[str] = []
    # ss:// can be in multiple forms. Handle SIP002 and legacy.
    raw = link.strip()
    if not raw.lower().startswith("ss://"):
        raise LinkParseError("not an ss link")
    # strip scheme
    body = raw[5:]
    name = ""
    if "#" in body:
        body, frag = body.split("#", 1)
        name = unquote(frag)
    # Remove /? plugin etc after '?'
    query = ""
    if "?" in body:
        body, query = body.split("?", 1)
    qs = parse_qs(query, keep_blank_values=True)

    # Try SIP002: ss://base64(method:pass)@host:port
    if "@" in body:
        userinfo, hostport = body.rsplit("@", 1)
        method, password = _parse_ss_userinfo(userinfo)
        if ":" not in hostport:
            raise LinkParseError("ss host:port missing")
        host, port_s = hostport.rsplit(":", 1)
        host = host.strip().strip("[]")
        port = int(port_s)
    else:
        # legacy whole-string base64: method:password@host:port
        try:
            decoded = _b64decode_text(body)
        except Exception as e:
            raise LinkParseError(f"invalid ss link encoding: {e}") from e
        if "@" not in decoded or ":" not in decoded:
            raise LinkParseError("invalid legacy ss format")
        creds, hostport = decoded.rsplit("@", 1)
        if ":" not in creds:
            raise LinkParseError("invalid ss credentials")
        method, password = creds.split(":", 1)
        host, port_s = hostport.rsplit(":", 1)
        host = host.strip().strip("[]")
        port = int(port_s)

    # plugin may exist but not supported in MVP
    if "plugin" in qs:
        warnings.append("ss plugin parameter is present but not supported in MVP; ignored")

    config = NodeConfig.model_validate(
        {
            "name": name,
            "protocol": "shadowsocks",
            "address": host,
            "port": port,
            "settings": {"method": method, "password": password},
            "streamSettings": {"network": "tcp", "security": "none"},
        }
    )
    config, errors, norm_warnings = normalize_and_validate_config(config)
    warnings.extend(norm_warnings)
    if errors:
        raise LinkParseError("; ".join(errors))
    return config, warnings


def parse_share_link(link: str) -> tuple[NodeConfig, list[str]]:
    link = (link or "").strip()
    if not link:
        raise LinkParseError("link is empty")
    lower = link.lower()
    if lower.startswith("vmess://"):
        return parse_vmess(link)
    if lower.startswith("vless://"):
        return parse_vless(link)
    if lower.startswith("trojan://"):
        return parse_trojan(link)
    if lower.startswith("ss://"):
        return parse_ss(link)
    raise LinkParseError("unsupported link scheme (supported: vmess/vless/trojan/ss)")
