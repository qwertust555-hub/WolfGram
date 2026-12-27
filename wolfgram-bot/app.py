
import os
import logging

import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.rows import dict_row

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("wolfgram")

DATABASE_URL = os.getenv("DATABASE_URL")

app = FastAPI(
    title="WolfGram API",
    description="Backend server for WolfGram",
    version="1.0.0",
)


def get_connection():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10,
    )


@app.on_event("startup")
def startup():
    if not DATABASE_URL:
        logger.warning("DATABASE_URL is not configured yet")
        return

    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_numbers (
                id BIGSERIAL PRIMARY KEY,
                phone VARCHAR(20) UNIQUE NOT NULL,
                country VARCHAR(10) NOT NULL,
                telegram_id BIGINT UNIQUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

    logger.info("WolfGram database initialized")


@app.get("/")
def home():
    return {
        "service": "WolfGram API",
        "status": "running"
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/database")
def database_status():
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")

        return {"database": "connected"}

    except Exception:
        logger.exception("Database connection failed")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


@app.get("/numbers/count")
def numbers_count():
    try:
        with get_connection() as conn:
            result = conn.execute(
                "SELECT COUNT(*) AS total FROM wolfgram_numbers"
            ).fetchone()

        return {"total": result["total"]}

    except Exception:
        logger.exception("Could not count numbers")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )
