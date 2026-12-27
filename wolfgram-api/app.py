
import os
import hmac
import hashlib
import secrets
import logging
import uuid

import psycopg
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel
from psycopg.rows import dict_row

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("wolfgram")

DATABASE_URL = os.getenv("DATABASE_URL")
INTERNAL_SECRET = os.getenv("WOLFGRAM_INTERNAL_SECRET")
BOT_USERNAME = "WolfGramShop_bot"

app = FastAPI(
    title="WolfGram API",
    description="WolfGram registration API",
    version="2.0.1",
)


def get_connection():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10,
    )


def hash_value(value):
    return hashlib.sha256(value.encode()).hexdigest()


def verify_internal_secret(secret):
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
            CREATE TABLE IF NOT EXISTS registration_sessions (
                id UUID PRIMARY KEY,
                start_token_hash VARCHAR(64) UNIQUE NOT NULL,
                telegram_id BIGINT,
                phone VARCHAR(40),
                otp_hash VARCHAR(64),
                expires_at TIMESTAMPTZ NOT NULL,
                verified BOOLEAN DEFAULT FALSE,
                link_used BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        conn.execute("""
            ALTER TABLE registration_sessions
            ADD COLUMN IF NOT EXISTS link_used
            BOOLEAN NOT NULL DEFAULT FALSE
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
    logger.info("WolfGram API database initialized")


class VerifyRequest(BaseModel):
    session_id: uuid.UUID
    code: str


class TelegramLinkRequest(BaseModel):
    start_token: str
    telegram_id: int


@app.get("/")
def home():
    return {"service": "WolfGram API", "status": "running"}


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


@app.post("/registration/start")
def registration_start():
    session_id = uuid.uuid4()
    start_token = secrets.token_urlsafe(32)

    with get_connection() as conn:
        conn.execute("""
            INSERT INTO registration_sessions
                (id, start_token_hash, expires_at)
            VALUES (%s, %s, NOW() + INTERVAL '10 minutes')
        """, (session_id, hash_value(start_token)))

    bot_url = f"https://t.me/{BOT_USERNAME}?start={start_token}"

    return {
        "session_id": str(session_id),
        "bot_url": bot_url,
        "expires_in": 600
    }


@app.post("/internal/telegram/link")
def telegram_link(
    data: TelegramLinkRequest,
    x_wolfgram_secret: str = Header(default="")
):
    verify_internal_secret(x_wolfgram_secret)

    if data.telegram_id <= 0:
        raise HTTPException(status_code=400, detail="Invalid Telegram ID")

    token_hash = hash_value(data.start_token)

    with get_connection() as conn:
        session = conn.execute("""
            SELECT id
            FROM registration_sessions
            WHERE start_token_hash = %s
              AND link_used = FALSE
              AND telegram_id IS NULL
              AND expires_at > NOW()
            FOR UPDATE
        """, (token_hash,)).fetchone()

        if not session:
            raise HTTPException(
                status_code=400,
                detail="Registration link expired or invalid"
            )

        existing = conn.execute("""
            SELECT id FROM wolfgram_numbers
            WHERE telegram_id = %s
        """, (data.telegram_id,)).fetchone()

        if existing:
            raise HTTPException(
                status_code=409,
                detail="Telegram account already registered"
            )

        country = secrets.choice(["+7", "+380"])

        counter = conn.execute("""
            INSERT INTO wolfgram_counters
                (country, current_number)
            VALUES (%s, 1)
            ON CONFLICT (country)
            DO UPDATE SET
                current_number =
                    wolfgram_counters.current_number + 1
            RETURNING current_number
        """, (country,)).fetchone()

        phone = f"{country}-WG-{counter['current_number']:08d}"
        code = f"{secrets.randbelow(1000000):06d}"

        conn.execute("""
            INSERT INTO wolfgram_numbers
                (phone, country, telegram_id)
            VALUES (%s, %s, %s)
        """, (phone, country, data.telegram_id))

        conn.execute("""
            UPDATE registration_sessions
            SET telegram_id = %s,
                phone = %s,
                otp_hash = %s,
                link_used = TRUE,
                expires_at = NOW() + INTERVAL '5 minutes'
            WHERE id = %s
        """, (
            data.telegram_id,
            phone,
            hash_value(code),
            session["id"]
        ))

    return {
        "phone": phone,
        "code": code,
        "expires_in": 300
    }


@app.post("/registration/verify")
def registration_verify(data: VerifyRequest):
    if len(data.code) != 6 or not data.code.isdigit():
        raise HTTPException(status_code=400, detail="Invalid code")

    with get_connection() as conn:
        session = conn.execute("""
            SELECT id, phone, otp_hash
            FROM registration_sessions
            WHERE id = %s
              AND telegram_id IS NOT NULL
              AND verified = FALSE
              AND expires_at > NOW()
        """, (data.session_id,)).fetchone()

        if not session:
            raise HTTPException(
                status_code=400,
                detail="Session expired or invalid"
            )

        if not hmac.compare_digest(
            session["otp_hash"] or "",
            hash_value(data.code)
        ):
            raise HTTPException(
                status_code=400,
                detail="Incorrect code"
            )

        conn.execute("""
            UPDATE registration_sessions
            SET verified = TRUE,
                otp_hash = NULL
            WHERE id = %s
        """, (data.session_id,))

    return {
        "status": "verified",
        "phone": session["phone"]
    }


@app.get("/numbers/count")
def numbers_count():
    with get_connection() as conn:
        result = conn.execute("""
            SELECT COUNT(*) AS total
            FROM wolfgram_numbers
        """).fetchone()

    return {"total": result["total"]}
