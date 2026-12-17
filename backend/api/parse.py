from __future__ import annotations

from fastapi import APIRouter

from core.link_parser import LinkParseError, parse_share_link
from core.models import ParseLinkRequest, ValidateRequest, GenerateConfigRequest
from core.validators import normalize_and_validate_config
from core.xray_config import build_xray_config, redact_config

router = APIRouter()


@router.post("/parse-link")
async def parse_link(req: ParseLinkRequest):
    try:
        config, warnings = parse_share_link(req.link)
        return {"ok": True, "config": config.model_dump(), "warnings": warnings}
    except LinkParseError as e:
        return {"ok": False, "error": str(e), "code": "LINK_PARSE_FAILED"}
    except Exception as e:
        return {"ok": False, "error": str(e), "code": "LINK_PARSE_FAILED"}


@router.post("/validate")
async def validate_config(req: ValidateRequest):
    normalized, errors, warnings = normalize_and_validate_config(req.config)
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "normalized": normalized.model_dump(),
    }


@router.post("/generate-config")
async def generate_config(req: GenerateConfigRequest):
    normalized, errors, warnings = normalize_and_validate_config(req.config)
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings}
    cfg = build_xray_config(normalized, inbound_port=10808, log_level="warning")
    return {"ok": True, "xrayConfig": cfg, "xrayConfigRedacted": redact_config(cfg), "warnings": warnings}
