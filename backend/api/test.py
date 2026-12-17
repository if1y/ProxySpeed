from __future__ import annotations

import asyncio
import json
import os

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from core.models import TestRequest
from core.speedtest import run_speed_test, run_speed_test_stream

router = APIRouter()

_MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT_TESTS", "1"))
_semaphore = asyncio.Semaphore(max(1, _MAX_CONCURRENT))


async def _acquire_slot():
    try:
        await asyncio.wait_for(_semaphore.acquire(), timeout=1 if _MAX_CONCURRENT <= 1 else 5)
        return True
    except asyncio.TimeoutError:
        return False


@router.post("/test")
async def test_node(req: TestRequest):
    got = await _acquire_slot()
    if not got:
        return {
            "ok": False,
            "errorStage": "BUSY",
            "error": "Another test is already running. Please wait and try again.",
        }
    try:
        result = await run_speed_test(req.config, req.options)
        return result
    finally:
        _semaphore.release()


@router.post("/test/stream")
async def test_node_stream(req: TestRequest):
    got = await _acquire_slot()
    if not got:
        async def busy():
            yield "data: " + json.dumps({
                "type": "result",
                "result": {
                    "ok": False,
                    "errorStage": "BUSY",
                    "error": "Another test is already running. Please wait and try again.",
                }
            }, ensure_ascii=False) + "\n\n"
        return StreamingResponse(busy(), media_type="text/event-stream")

    async def event_gen():
        try:
            async for evt in run_speed_test_stream(req.config, req.options):
                yield "data: " + json.dumps(evt, ensure_ascii=False) + "\n\n"
        finally:
            _semaphore.release()

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(event_gen(), media_type="text/event-stream", headers=headers)
