import structlog
from fastapi import FastAPI

from src.infrastructure.persistence import init_db

logger = structlog.get_logger(__name__)

app = FastAPI(
    title="YouTube Automation System",
    description="Modular, secure, automated system for YouTube channel management",
    version="0.1.0",
)


@app.on_event("startup")
async def startup_event():
    logger.info("startup", message="Initializing database")
    await init_db()
    logger.info("startup_complete", message="API ready")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/")
async def root():
    return {
        "name": "YouTube Automation System",
        "version": "0.1.0",
        "endpoints": {"/health": "Health check"},
    }
