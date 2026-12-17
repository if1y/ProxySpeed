import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.parse import router as parse_router
from api.test import router as test_router
from api.schema import router as schema_router

app = FastAPI(title="Xray Web Tester", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(schema_router, prefix="/api")
app.include_router(parse_router, prefix="/api")
app.include_router(test_router, prefix="/api")


@app.get("/api/health")
async def health():
    from core.xray_runner import get_xray_version

    version = await get_xray_version()
    return {"ok": True, "xrayVersion": version}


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
