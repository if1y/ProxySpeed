from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


def _find_xray_binary() -> str:
    env = os.environ.get("XRAY_BIN")
    if env and Path(env).exists():
        return env
    for name in ("xray", "xray-core", "xray.exe"):
        p = shutil.which(name)
        if p:
            return p
    # common locations
    for candidate in ("/usr/local/bin/xray", "/usr/bin/xray", "/app/bin/xray"):
        if Path(candidate).exists():
            return candidate
    return "xray"


async def get_xray_version() -> Optional[str]:
    xray_bin = _find_xray_binary()
    try:
        proc = await asyncio.create_subprocess_exec(
            xray_bin,
            "version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
        except asyncio.TimeoutError:
            proc.kill()
            return None
        if proc.returncode != 0:
            return None
        text = (out or b"").decode(errors="ignore").strip()
        # first line usually: "Xray 1.8.24 (...)"
        line = text.splitlines()[0] if text else ""
        return line or None
    except Exception:
        return None


def _reserve_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _wait_for_port(host: str, port: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.5)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return True
        except Exception:
            await asyncio.sleep(0.1)
    return False


def _mask_sensitive_line(line: str) -> str:
    # simple masking for common secrets in logs/config echoes
    import re

    patterns = [
        (re.compile(r'("?(?:id|password|publicKey|shortId|privateKey|seed)"?\s*[:=]\s*"?)([^"\s,}]+)("?)', re.I), r"\1***\3"),
        (re.compile(r"(uuid=)([^\s&]+)", re.I), r"\1***"),
        (re.compile(r"(pass(?:word)?=)([^\s&]+)", re.I), r"\1***"),
    ]
    out = line
    for pat, repl in patterns:
        out = pat.sub(repl, out)
    return out


@dataclass
class XrayProcess:
    proc: asyncio.subprocess.Process
    temp_dir: Path
    config_path: Path
    port: int
    log_lines: list[str] = field(default_factory=list)
    _reader_task: Optional[asyncio.Task] = None

    async def stop(self) -> None:
        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except Exception:
                pass
        if self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(self.proc.wait(), timeout=2)
                except Exception:
                    pass
        # cleanup temp dir
        try:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        except Exception:
            pass

    def tail_log(self, max_lines: int = 80) -> list[str]:
        return self.log_lines[-max_lines:]


async def _read_process_output(proc: asyncio.subprocess.Process, sink: list[str], limit: int = 400) -> None:
    try:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode(errors="ignore").rstrip("\n\r")
            text = _mask_sensitive_line(text)
            sink.append(text)
            if len(sink) > limit:
                # keep last `limit`
                del sink[: len(sink) - limit]
    except asyncio.CancelledError:
        return
    except Exception:
        return


async def start_xray(config: dict[str, Any], startup_timeout: float = 8.0) -> XrayProcess:
    xray_bin = _find_xray_binary()
    port = _reserve_free_port()
    # update inbound port in config
    config = json.loads(json.dumps(config))  # deep copy
    if config.get("inbounds"):
        config["inbounds"][0]["port"] = port

    temp_dir = Path(tempfile.mkdtemp(prefix="xray-test-"))
    config_path = temp_dir / "config.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")

    proc = await asyncio.create_subprocess_exec(
        xray_bin,
        "run",
        "-c",
        str(config_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    log_lines: list[str] = []
    reader_task = asyncio.create_task(_read_process_output(proc, log_lines))
    xproc = XrayProcess(proc=proc, temp_dir=temp_dir, config_path=config_path, port=port, log_lines=log_lines, _reader_task=reader_task)

    # wait for port ready or early exit
    deadline = time.time() + startup_timeout
    while time.time() < deadline:
        if proc.returncode is not None:
            # process exited early
            await asyncio.sleep(0.1)  # let reader drain
            await xproc.stop()
            raise RuntimeError("xray exited early: " + " | ".join(log_lines[-10:]))
        if await _wait_for_port("127.0.0.1", port, timeout=0.3):
            return xproc
        await asyncio.sleep(0.1)

    # timeout
    await xproc.stop()
    raise TimeoutError("xray did not become ready in time: " + " | ".join(log_lines[-10:]))
