import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from mediafusion.api import router
from mediafusion.config import get_settings
from mediafusion.database import init_db
from mediafusion.enrichment import close_shared_clients
from mediafusion.image_proxy import close_proxy
from mediafusion.image_proxy import router as image_router
from mediafusion.scheduler import scheduler_loop
from mediafusion.tvbox_api import router as tvbox_router

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    settings.artwork_dir.mkdir(parents=True, exist_ok=True)
    settings.img_cache_dir.mkdir(parents=True, exist_ok=True)
    init_db()
    task = asyncio.create_task(scheduler_loop(), name="mediafusion-scheduler")
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await close_proxy()
        await close_shared_clients()


app = FastAPI(title=get_settings().app_name, version="0.6.0", lifespan=lifespan)
# TVBox clients are native apps and ignore CORS, but WebView/浏览器调试需要它。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api/v1")
app.include_router(tvbox_router, prefix="/api/v1")
app.include_router(image_router, prefix="/api/v1")
app.mount("/artwork", StaticFiles(directory=str(get_settings().artwork_dir), check_dir=False), name="artwork")
app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR)), name="assets")


@app.get("/")
def home():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "service": "mediafusion"}
