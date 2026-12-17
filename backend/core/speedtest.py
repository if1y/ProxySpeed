from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

import httpx

from .models import NodeConfig, TestOptions
from .validators import normalize_and_validate_config, validate_test_options
from .xray_config import build_xray_config
from .xray_runner import start_xray


class TestError(Exception):
    def __init__(self, stage: str, message: str, details: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.details = details or {}


async def _probe_once(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    r = await client.get(url)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    # drain small body (204 has none)
    _ = r.content
    return {"ok": r.status_code in (200, 204), "httpCode": r.status_code, "ms": round(elapsed_ms, 2)}


async def _measure_download(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    max_seconds: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    bytes_read = 0
    capped = False
    status_code: Optional[int] = None
    async with client.stream("GET", url) as r:
        status_code = r.status_code
        if r.status_code >= 400:
            # read a little to surface error
            body = await r.aread()
            raise RuntimeError(f"download HTTP {r.status_code}: {body[:200]!r}")
        async for chunk in r.aiter_bytes(chunk_size=64 * 1024):
            if not chunk:
                continue
            bytes_read += len(chunk)
            elapsed = time.perf_counter() - t0
            if bytes_read >= max_bytes:
                capped = True
                break
            if elapsed >= max_seconds:
                capped = True
                break
    duration = time.perf_counter() - t0
    duration_ms = max(1, int(duration * 1000))
    mbps = (bytes_read * 8 / duration) / 1_000_000 if duration > 0 else 0.0
    mbytes_per_sec = (bytes_read / duration) / (1024 * 1024) if duration > 0 else 0.0
    return {
        "ok": True,
        "httpCode": status_code,
        "bytes": bytes_read,
        "durationMs": duration_ms,
        "mbps": round(mbps, 2),
        "mbytesPerSec": round(mbytes_per_sec, 2),
        "capped": capped,
    }


async def run_speed_test(config: NodeConfig, options: TestOptions) -> dict[str, Any]:
    # Validate
    normalized, errors, warnings = normalize_and_validate_config(config)
    opt_errors = validate_test_options(options.model_dump())
    if errors or opt_errors:
        raise TestError("INVALID_CONFIG", "; ".join(errors + opt_errors), {"warnings": warnings})

    log_level = (options.logLevel or os.environ.get("XRAY_LOG_LEVEL", "warning")).lower()
    # Build config later with chosen port by runner; but runner takes config and replaces port.
    # Use placeholder port 0.
    xray_config = build_xray_config(normalized, inbound_port=0, log_level=log_level)

    result: dict[str, Any] = {
        "ok": False,
        "config": normalized.model_dump(),
        "warnings": warnings,
        "connectivity": None,
        "latencyMs": None,
        "download": None,
        "upload": None,
        "xray": {"started": False, "bootstrapMs": None, "exitCode": None},
        "logTail": [],
        "errorStage": None,
        "error": None,
    }

    xproc = None
    t_start = time.perf_counter()
    try:
        # Start xray
        try:
            xproc = await start_xray(xray_config, startup_timeout=min(10.0, max(5.0, options.timeoutSec / 3)))
        except Exception as e:
            raise TestError("XRAY_START_FAILED", str(e))

        result["xray"]["started"] = True
        result["xray"]["bootstrapMs"] = int((time.perf_counter() - t_start) * 1000)

        proxy_url = f"socks5h://127.0.0.1:{xproc.port}"
        timeout = httpx.Timeout(options.timeoutSec, connect=min(10.0, options.timeoutSec))
        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
        async with httpx.AsyncClient(proxy=proxy_url, timeout=timeout, limits=limits, follow_redirects=True, verify=True) as client:
            # Connectivity / latency
            samples: list[float] = []
            last_probe: Optional[dict[str, Any]] = None
            try:
                for _ in range(options.runs):
                    probe = await _probe_once(client, options.connectivityUrl)
                    last_probe = probe
                    if not probe["ok"]:
                        raise RuntimeError(f"connectivity check returned HTTP {probe['httpCode']}")
                    samples.append(float(probe["ms"]))
            except Exception as e:
                result["connectivity"] = {
                    "ok": False,
                    "httpCode": (last_probe or {}).get("httpCode"),
                    "error": str(e),
                }
                result["latencyMs"] = {"min": None, "avg": None, "max": None, "samples": samples}
                raise TestError("PROXY_CONNECT_FAILED", str(e))

            result["connectivity"] = {"ok": True, "httpCode": last_probe.get("httpCode") if last_probe else None, "error": None}
            result["latencyMs"] = {
                "min": round(min(samples), 2) if samples else None,
                "avg": round(sum(samples) / len(samples), 2) if samples else None,
                "max": round(max(samples), 2) if samples else None,
                "samples": [round(s, 2) for s in samples],
            }

            # Download speed
            try:
                dl = await _measure_download(
                    client,
                    options.downloadUrl,
                    max_bytes=options.downloadMaxBytes,
                    max_seconds=options.downloadMaxSeconds,
                )
                result["download"] = dl
            except Exception as e:
                result["download"] = {"ok": False, "error": str(e)}
                raise TestError("DOWNLOAD_FAILED", str(e))

            # Upload (optional, not implemented against arbitrary target)
            if options.includeUpload:
                result["upload"] = {
                    "ok": False,
                    "skipped": True,
                    "reason": "Upload test is not enabled in MVP (no standard target configured).",
                }

        result["ok"] = True
        return result

    except TestError as e:
        result["ok"] = False
        result["errorStage"] = e.stage
        result["error"] = e.message
        if e.details.get("warnings"):
            # merge
            existing = result.get("warnings") or []
            result["warnings"] = list(dict.fromkeys(existing + e.details["warnings"]))
        return result
    except asyncio.TimeoutError as e:
        result["ok"] = False
        result["errorStage"] = "TIMEOUT"
        result["error"] = str(e) or "Test timed out"
        return result
    except Exception as e:
        result["ok"] = False
        result["errorStage"] = result.get("errorStage") or "INTERNAL_ERROR"
        result["error"] = str(e)
        return result
    finally:
        if xproc is not None:
            result["xray"]["exitCode"] = xproc.proc.returncode
            result["logTail"] = xproc.tail_log(120)
            await xproc.stop()
        result["durationMs"] = int((time.perf_counter() - t_start) * 1000)
