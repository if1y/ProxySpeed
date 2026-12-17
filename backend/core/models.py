from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

Protocol = Literal["vmess", "vless", "trojan", "shadowsocks"]
Network = Literal["tcp", "ws", "grpc", "httpupgrade", "xhttp"]
Security = Literal["none", "tls", "reality"]


class TLSSettings(BaseModel):
    serverName: Optional[str] = None
    alpn: list[str] = Field(default_factory=list)
    fingerprint: Optional[str] = None
    allowInsecure: bool = False

    @field_validator("alpn", mode="before")
    @classmethod
    def _coerce_alpn(cls, v: Any) -> list[str]:
        if v is None or v == "":
            return []
        if isinstance(v, str):
            # allow comma separated
            return [s.strip() for s in v.split(",") if s.strip()]
        if isinstance(v, list):
            return [str(s).strip() for s in v if str(s).strip()]
        return []


class RealitySettings(BaseModel):
    serverName: Optional[str] = None
    publicKey: Optional[str] = None
    shortId: Optional[str] = ""
    fingerprint: Optional[str] = None
    spiderX: Optional[str] = "/"


class WSSettings(BaseModel):
    path: str = "/"
    host: Optional[str] = None
    headers: dict[str, str] = Field(default_factory=dict)


class GrpcSettings(BaseModel):
    serviceName: str = ""
    multiMode: bool = False
    authority: Optional[str] = None


class HttpUpgradeSettings(BaseModel):
    path: str = "/"
    host: Optional[str] = None


class XHTTPSettings(BaseModel):
    path: str = "/"
    host: Optional[str] = None
    mode: Optional[str] = None  # auto/packet-up/stream-up/stream-one (xray version dependent)


class TCPSettings(BaseModel):
    headerType: str = "none"


class StreamSettings(BaseModel):
    network: Network = "tcp"
    security: Security = "none"
    tlsSettings: TLSSettings = Field(default_factory=TLSSettings)
    realitySettings: RealitySettings = Field(default_factory=RealitySettings)
    wsSettings: WSSettings = Field(default_factory=WSSettings)
    grpcSettings: GrpcSettings = Field(default_factory=GrpcSettings)
    httpupgradeSettings: HttpUpgradeSettings = Field(default_factory=HttpUpgradeSettings)
    xhttpSettings: XHTTPSettings = Field(default_factory=XHTTPSettings)
    tcpSettings: TCPSettings = Field(default_factory=TCPSettings)


class MuxSettings(BaseModel):
    enabled: bool = False
    concurrency: int = 8


class NodeConfig(BaseModel):
    name: str = ""
    protocol: Protocol
    address: str
    port: int = Field(..., ge=1, le=65535)
    # protocol-specific settings are kept flexible but validated in validators.py
    settings: dict[str, Any] = Field(default_factory=dict)
    streamSettings: StreamSettings = Field(default_factory=StreamSettings)
    mux: MuxSettings = Field(default_factory=MuxSettings)

    @field_validator("address")
    @classmethod
    def _strip_address(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("address is required")
        # disallow whitespace/control chars
        if any(ch.isspace() for ch in v):
            raise ValueError("address must not contain whitespace")
        return v

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        return (v or "").strip()


class TestOptions(BaseModel):
    connectivityUrl: str = "https://cp.cloudflare.com/generate_204"
    downloadUrl: str = "http://cachefly.cachefly.net/100mb.test"
    runs: int = Field(default=3, ge=1, le=10)
    timeoutSec: int = Field(default=3600, ge=5, le=3600)
    downloadMaxBytes: int | None = Field(default=None, ge=1024)  # None = download full file
    downloadMaxSeconds: int | None = Field(default=None, ge=2)    # None = no time cap
    includeUpload: bool = False  # MVP default off (not implemented as real upload target)
    logLevel: str = Field(default="warning")


class ParseLinkRequest(BaseModel):
    link: str


class ValidateRequest(BaseModel):
    config: NodeConfig


class GenerateConfigRequest(BaseModel):
    config: NodeConfig


class TestRequest(BaseModel):
    config: NodeConfig
    options: TestOptions = Field(default_factory=TestOptions)
