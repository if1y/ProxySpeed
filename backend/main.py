import os
from pathlib import Path

import hmac
import os

from fastapi import FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api.parse import router as parse_router
from api.test import router as test_router
from api.schema import router as schema_router

app = FastAPI(title="Xray Web Tester", version="0.1.0")

WEB_PASSWORD = os.environ.get("WEB_PASSWORD", "").strip()
ACCESS_HEADER = "x-access-password"

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*", ACCESS_HEADER],
)


def _password_ok(value: str | None) -> bool:
    if not WEB_PASSWORD:
        return True
    if not value:
        return False
    return hmac.compare_digest(value, WEB_PASSWORD)


@app.middleware("http")
async def access_password_middleware(request: Request, call_next):
    path = request.url.path
    # static/index and auth endpoints are always reachable; API endpoints require the header.
    if path.startswith("/api/") and path != "/api/access/verify":
        if not _password_ok(request.headers.get(ACCESS_HEADER)):
            return JSONResponse(
                status_code=401,
                content={"ok": False, "error": "WEB_PASSWORD_REQUIRED", "errorStage": "UNAUTHORIZED"},
            )
    return await call_next(request)


@app.get("/api/access/verify")
async def verify_access(x_access_password: str | None = Header(default=None, alias=ACCESS_HEADER)):
    return {"ok": _password_ok(x_access_password), "required": bool(WEB_PASSWORD)}


@app.get("/api/health")
async def health():
    from core.xray_runner import get_xray_version

    version = await get_xray_version()
    return {"ok": True, "xrayVersion": version, "accessRequired": bool(WEB_PASSWORD)}


app.include_router(schema_router, prefix="/api")
app.include_router(parse_router, prefix="/api")
app.include_router(test_router, prefix="/api")


# Serve frontend static files if built
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        # Don't swallow API routes; let FastAPI return 404 for unknown API paths.
        if full_path == "api" or full_path.startswith("api/"):
            return {"ok": False, "error": "Not found"}
        index = FRONTEND_DIST / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return {"ok": False, "error": "Frontend not built"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8080")),
        reload=False,
    )
