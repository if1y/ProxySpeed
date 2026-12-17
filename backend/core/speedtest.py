from __future__ import annotations

import asyncio
import os
import time
from typing import Any, AsyncIterator, Optional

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
    _ = r.content
    return {"ok": r.status_code in (200, 204), "httpCode": r.status_code, "ms": round(elapsed_ms, 2)}


async def _measure_download(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int | None,
    max_seconds: int | None,
    on_progress=None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    bytes_read = 0
    capped = False
    status_code: Optional[int] = None
    total_bytes: int | None = None
    async with client.stream("GET", url) as r:
        status_code = r.status_code
        if r.status_code >= 400:
            body = await r.aread()
            raise RuntimeError(f"download HTTP {r.status_code}: {body[:200]!r}")
        clen = r.headers.get("content-length")
        if clen:
            try:
                total_bytes = int(clen)
            except Exception:
                total_bytes = None
        last_emit = 0.0
        async for chunk in r.aiter_bytes(chunk_size=64 * 1024):
            if not chunk:
                continue
            bytes_read += len(chunk)
            elapsed = time.perf_counter() - t0
            now = time.perf_counter()
            if on_progress and (now - last_emit >= 0.2 or (total_bytes and bytes_read >= total_bytes)):
                last_emit = now
                pct = (bytes_read / total_bytes * 100) if total_bytes else None
                await on_progress({
                    "bytes": bytes_read,
                    "totalBytes": total_bytes,
                    "elapsedMs": int(elapsed * 1000),
                    "mbps": round((bytes_read * 8 / elapsed) / 1_000_000, 2) if elapsed > 0 else 0.0,
                    "mbytesPerSec": round((bytes_read / elapsed) / (1024 * 1024), 2) if elapsed > 0 else 0.0,
                    "percent": round(pct, 2) if pct is not None else None,
                })
            if max_bytes is not None and bytes_read >= max_bytes:
                capped = True
                break
            if max_seconds is not None and elapsed >= max_seconds:
                capped = True
                break
    duration = time.perf_counter() - t0
    duration_ms = max(1, int(duration * 1000))
    mbps = (bytes_read * 8 / duration) / 1_000_000 if duration > 0 else 0.0
    mbytes_per_sec = (bytes_read / duration) / (1024 * 1024) if duration > 0 else 0.0
    # final progress emit
    if on_progress:
        pct = (bytes_read / total_bytes * 100) if total_bytes else None
        await on_progress({
            "bytes": bytes_read,
            "totalBytes": total_bytes,
            "elapsedMs": duration_ms,
            "mbps": round(mbps, 2),
            "mbytesPerSec": round(mbytes_per_sec, 2),
            "percent": round(pct, 2) if pct is not None else None,
            "done": True,
        })
    return {
        "ok": True,
        "httpCode": status_code,
        "bytes": bytes_read,
        "totalBytes": total_bytes,
        "durationMs": duration_ms,
        "mbps": round(mbps, 2),
        "mbytesPerSec": round(mbytes_per_sec, 2),
        "capped": capped,
    }


async def run_speed_test_stream(config: NodeConfig, options: TestOptions) -> AsyncIterator[dict[str, Any]]:
    """Yield progress events and finish with a final 'result' event."""
    normalized, errors, warnings = normalize_and_validate_config(config)
    opt_errors = validate_test_options(options.model_dump())
    if errors or opt_errors:
        yield {
            "type": "result",
            "result": {
                "ok": False,
                "config": normalized.model_dump(),
                "warnings": warnings,
                "errorStage": "INVALID_CONFIG",
                "error": "; ".join(errors + opt_errors),
            },
        }
        return

    log_level = (options.logLevel or os.environ.get("XRAY_LOG_LEVEL", "warning")).lower()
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
        yield {"type": "stage", "stage": "starting_xray", "message": "启动 xray-core..."}
        try:
            xproc = await start_xray(xray_config, startup_timeout=min(12.0, max(5.0, options.timeoutSec / 3)))
        except Exception as e:
            raise TestError("XRAY_START_FAILED", str(e))

        result["xray"]["started"] = True
        result["xray"]["bootstrapMs"] = int((time.perf_counter() - t_start) * 1000)
        yield {
            "type": "stage",
            "stage": "xray_started",
            "message": "xray 已启动，开始连通性测试...",
            "bootstrapMs": result["xray"]["bootstrapMs"],
        }

        proxy_url = f"socks5h://127.0.0.1:{xproc.port}"
        timeout = httpx.Timeout(options.timeoutSec, connect=min(10.0, options.timeoutSec))
        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5)
        async with httpx.AsyncClient(proxy=proxy_url, timeout=timeout, limits=limits, follow_redirects=True, verify=True) as client:
            # Connectivity / latency
            yield {"type": "stage", "stage": "latency", "message": "测试连通性与延迟..."}
            samples: list[float] = []
            last_probe: Optional[dict[str, Any]] = None
            try:
                for i in range(options.runs):
                    probe = await _probe_once(client, options.connectivityUrl)
                    last_probe = probe
                    if not probe["ok"]:
                        raise RuntimeError(f"connectivity check returned HTTP {probe['httpCode']}")
                    samples.append(float(probe["ms"]))
                    yield {
                        "type": "latency_sample",
                        "index": i + 1,
                        "total": options.runs,
                        "ms": probe["ms"],
                        "httpCode": probe["httpCode"],
                    }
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
            yield {"type": "latency_done", "connectivity": result["connectivity"], "latencyMs": result["latencyMs"]}

            # Download speed
            yield {"type": "stage", "stage": "download", "message": "开始下载测速..."}
            try:
                async def on_progress(p: dict[str, Any]):
                    # wrap as event
                    pass

                # We need to yield from inside callback; collect via queue
                q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

                async def on_prog(p: dict[str, Any]):
                    await q.put({"type": "download_progress", **p})

                async def run_dl():
                    return await _measure_download(
                        client,
                        options.downloadUrl,
                        max_bytes=options.downloadMaxBytes,
                        max_seconds=options.downloadMaxSeconds,
                        on_progress=on_prog,
                    )

                dl_task = asyncio.create_task(run_dl())
                while True:
                    if dl_task.done() and q.empty():
                        break
                    try:
                        evt = await asyncio.wait_for(q.get(), timeout=0.2)
                        yield evt
                    except asyncio.TimeoutError:
                        if dl_task.done():
                            # drain remaining
                            while not q.empty():
                                yield q.get_nowait()
                            break
                dl = dl_task.result()
                result["download"] = dl
                yield {"type": "download_done", "download": dl}
            except Exception as e:
                result["download"] = {"ok": False, "error": str(e)}
                raise TestError("DOWNLOAD_FAILED", str(e))

            if options.includeUpload:
                result["upload"] = {
                    "ok": False,
                    "skipped": True,
                    "reason": "Upload test is not enabled in MVP (no standard target configured).",
                }

        result["ok"] = True
    except TestError as e:
        result["ok"] = False
        result["errorStage"] = e.stage
        result["error"] = e.message
        if e.details.get("warnings"):
            existing = result.get("warnings") or []
            result["warnings"] = list(dict.fromkeys(existing + e.details["warnings"]))
    except asyncio.TimeoutError as e:
        result["ok"] = False
        result["errorStage"] = "TIMEOUT"
        result["error"] = str(e) or "Test timed out"
    except Exception as e:
        result["ok"] = False
        result["errorStage"] = result.get("errorStage") or "INTERNAL_ERROR"
        result["error"] = str(e)
    finally:
        if xproc is not None:
            result["xray"]["exitCode"] = xproc.proc.returncode
            result["logTail"] = xproc.tail_log(120)
            await xproc.stop()
        result["durationMs"] = int((time.perf_counter() - t_start) * 1000)

    yield {"type": "result", "result": result}


async def run_speed_test(config: NodeConfig, options: TestOptions) -> dict[str, Any]:
    final: dict[str, Any] | None = None
    async for evt in run_speed_test_stream(config, options):
        if evt.get("type") == "result":
            final = evt.get("result")
    return final or {"ok": False, "errorStage": "INTERNAL_ERROR", "error": "No result produced"}
