from contextlib import asynccontextmanager
from fastapi import FastAPI
from mediafusion.api import router
from mediafusion.config import get_settings
from mediafusion.database import init_db
@asynccontextmanager
async def lifespan(_:FastAPI):
    init_db();yield
app=FastAPI(title=get_settings().app_name,version="0.1.0",lifespan=lifespan)
app.include_router(router,prefix="/api/v1")
@app.get("/health")
def health(): return {"status":"ok","service":"MediaFusion"}
