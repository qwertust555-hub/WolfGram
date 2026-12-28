
import os
import hmac
import hashlib
import secrets
import logging

import psycopg
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel
from psycopg.rows import dict_row

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("wolfgram")

DATABASE_URL = os.getenv("DATABASE_URL")
INTERNAL_SECRET = os.getenv("WOLFGRAM_INTERNAL_SECRET")

app = FastAPI(
    title="WolfGram API",
    description="WolfGram backend",
    version="3.0.0",
)


def get_connection():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10,
    )


def verify_secret(secret):
    if not INTERNAL_SECRET or not secret:
        raise HTTPException(status_code=403, detail="Forbidden")

    if not hmac.compare_digest(secret, INTERNAL_SECRET):
        raise HTTPException(status_code=403, detail="Forbidden")


def create_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_numbers (
                id BIGSERIAL PRIMARY KEY,
                phone VARCHAR(40) UNIQUE NOT NULL,
                country VARCHAR(10) NOT NULL,
                telegram_id BIGINT UNIQUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_counters (
                country VARCHAR(10) PRIMARY KEY,
                current_number BIGINT NOT NULL DEFAULT 0
            )
        """)


@app.on_event("startup")
def startup():
    if not DATABASE_URL:
        logger.warning("DATABASE_URL is not configured")
        return

    create_tables()
    logger.info("WolfGram database initialized")


class NumberRequest(BaseModel):
    telegram_id: int
    country: str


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


@app.post("/internal/numbers/issue")
def issue_number(
    data: NumberRequest,
    x_wolfgram_secret: str = Header(default="")
):
    verify_secret(x_wolfgram_secret)

    if data.telegram_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram ID"
        )

    if data.country not in ["+7", "+380"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid country"
        )

    try:
        with get_connection() as conn:
            existing = conn.execute("""
                SELECT phone, country
                FROM wolfgram_numbers
                WHERE telegram_id = %s
            """, (data.telegram_id,)).fetchone()

            if existing:
                return {
                    "status": "already_exists",
                    "phone": existing["phone"],
                    "country": existing["country"]
                }

            counter = conn.execute("""
                INSERT INTO wolfgram_counters
                    (country, current_number)
                VALUES (%s, 1)
                ON CONFLICT (country)
                DO UPDATE SET
                    current_number =
                        wolfgram_counters.current_number + 1
                RETURNING current_number
            """, (data.country,)).fetchone()

            phone = (
                f"{data.country}-WG-"
                f"{counter['current_number']:08d}"
            )

            created = conn.execute("""
                INSERT INTO wolfgram_numbers
                    (phone, country, telegram_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (telegram_id) DO NOTHING
                RETURNING phone, country
            """, (
                phone,
                data.country,
                data.telegram_id
            )).fetchone()

            if not created:
                existing = conn.execute("""
                    SELECT phone, country
                    FROM wolfgram_numbers
                    WHERE telegram_id = %s
                """, (data.telegram_id,)).fetchone()

                return {
                    "status": "already_exists",
                    "phone": existing["phone"],
                    "country": existing["country"]
                }

        return {
            "status": "created",
            "phone": phone,
            "country": data.country
        }

    except Exception:
        logger.exception("Could not issue WolfGram number")
        raise HTTPException(
            status_code=503,
            detail="Could not issue number"
        )



@app.get("/internal/numbers/my")
def my_number(
    telegram_id: int,
    x_wolfgram_secret: str = Header(default="")
):
    verify_secret(x_wolfgram_secret)

    if telegram_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram ID"
        )

    try:
        with get_connection() as conn:
            result = conn.execute("""
                SELECT phone, country
                FROM wolfgram_numbers
                WHERE telegram_id = %s
            """, (telegram_id,)).fetchone()

        if not result:
            return {"status": "not_found"}

        return {
            "status": "found",
            "phone": result["phone"],
            "country": result["country"]
        }

    except Exception:
        logger.exception("Could not retrieve WolfGram number")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


@app.get("/numbers/count")
def numbers_count():
    try:
        with get_connection() as conn:
            result = conn.execute("""
                SELECT COUNT(*) AS total
                FROM wolfgram_numbers
            """).fetchone()

        return {"total": result["total"]}

    except Exception:
        logger.exception("Could not count numbers")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )
