from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter

from core.models import TestRequest
from core.speedtest import run_speed_test

router = APIRouter()

_MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT_TESTS", "1"))
_semaphore = asyncio.Semaphore(max(1, _MAX_CONCURRENT))


@router.post("/test")
async def test_node(req: TestRequest):
    if _semaphore.locked() and _MAX_CONCURRENT <= 1:
        # friendly quick rejection when obviously busy (single slot)
        # but still allow waiting path when MAX_CONCURRENT > 1 by using semaphore below
        pass

    try:
        await asyncio.wait_for(_semaphore.acquire(), timeout=1 if _MAX_CONCURRENT <= 1 else 5)
    except asyncio.TimeoutError:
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
