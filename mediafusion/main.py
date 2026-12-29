from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mediafusion.api import router
from mediafusion.config import get_settings
from mediafusion.database import init_db
FRONTEND_DIR=Path(__file__).resolve().parent.parent/"frontend"
@asynccontextmanager
async def lifespan(_:FastAPI):
    settings=get_settings()
    settings.artwork_dir.mkdir(parents=True,exist_ok=True)
    init_db()
    yield
app=FastAPI(title=get_settings().app_name,version="0.3.0",lifespan=lifespan)
app.include_router(router,prefix="/api/v1")
app.mount("/artwork",StaticFiles(directory=str(get_settings().artwork_dir),check_dir=False),name="artwork")
app.mount("/assets",StaticFiles(directory=FRONTEND_DIR),name="assets")
@app.get("/")
def home(): return FileResponse(FRONTEND_DIR/"index.html")
@app.get("/health")
def health(): return {"status":"ok","service":"mediafusion"}
