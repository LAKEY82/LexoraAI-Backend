from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import settings
from app.api.v1.router import api_router

from app.db.session import (
    connect_to_database,
    close_database
)

from app.db.indexes import initialize_database


@asynccontextmanager
async def lifespan(app: FastAPI):

    # 1. Connect to MongoDB.
    await connect_to_database()

    # 2. Initialize collections and indexes.
    await initialize_database()

    yield

    # 3. Close MongoDB connection.
    await close_database()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan
)


app.include_router(api_router, prefix="/api/v1")

@app.get("/")
async def root():

    return {
        "message": "Contract Intelligence API is running"
    }