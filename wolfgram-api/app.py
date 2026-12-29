
import os
import hmac
import hashlib
import secrets
import logging
import json
import urllib.request
import urllib.error

import psycopg
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel
from psycopg.rows import dict_row

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("wolfgram")

DATABASE_URL = os.getenv("DATABASE_URL")
INTERNAL_SECRET = os.getenv("WOLFGRAM_INTERNAL_SECRET")
BOT_TOKEN = os.getenv("WOLFGRAM_BOT_TOKEN")

OTP_LIFETIME_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_COOLDOWN_SECONDS = 60
SESSION_LIFETIME_DAYS = 30

app = FastAPI(
    title="WolfGram API",
    description="WolfGram backend",
    version="4.0.0",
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

        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_otp (
                phone VARCHAR(40) PRIMARY KEY,
                code_hash VARCHAR(64) NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_sessions (
                id BIGSERIAL PRIMARY KEY,
                phone VARCHAR(40) NOT NULL,
                token_hash VARCHAR(64) UNIQUE NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                expires_at TIMESTAMPTZ NOT NULL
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


class LoginRequest(BaseModel):
    phone: str


class VerifyCodeRequest(BaseModel):
    phone: str
    code: str


def send_telegram_message(telegram_id, message):
    if not BOT_TOKEN:
        raise RuntimeError("WOLFGRAM_BOT_TOKEN is not configured")

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    payload = json.dumps({
        "chat_id": telegram_id,
        "text": message,
    }).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise RuntimeError("Telegram could not deliver the message")


def make_code_hash(phone, code):
    value = f"{phone}:{code}".encode("utf-8")
    return hmac.new(
        INTERNAL_SECRET.encode("utf-8"),
        value,
        hashlib.sha256,
    ).hexdigest()


@app.get("/")
def home():
    return {
        "service": "WolfGram API",
        "status": "running",
        "version": "4.0.0",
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
            detail="Database unavailable",
        )


@app.post("/internal/numbers/issue")
def issue_number(
    data: NumberRequest,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    if data.telegram_id <= 0:
                raise HTTPException(
            status_code=400,
            detail="Invalid Telegram ID",
        )

    if data.country not in ["+7", "+380"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid country",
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
                    "country": existing["country"],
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

            digits_count = 9 if data.country == "+380" else 10

            phone = (
                f"{data.country}"
                f"{counter['current_number']:0{digits_count}d}"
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
                data.telegram_id,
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
                    "country": existing["country"],
                }

        return {
            "status": "created",
            "phone": phone,
            "country": data.country,
        }

    except Exception:
        logger.exception("Could not issue WolfGram number")
        raise HTTPException(
            status_code=503,
            detail="Could not issue number",
        )


@app.get("/internal/numbers/my")
def my_number(
    telegram_id: int,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    if telegram_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram ID",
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
            "country": result["country"],
        }

    except Exception:
        logger.exception("Could not retrieve WolfGram number")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )


@app.post("/auth/request-code")
def request_login_code(data: LoginRequest):
    phone = data.phone.strip()

    if not phone or len(phone) > 40:
        raise HTTPException(
            status_code=400,
            detail="Invalid phone",
        )

    try:
        with get_connection() as conn:
            user = conn.execute("""
                SELECT telegram_id
                FROM wolfgram_numbers
                WHERE phone = %s
            """, (phone,)).fetchone()

            # Не раскрываем, зарегистрирован ли такой номер.
            if not user or not user["telegram_id"]:
                return {
                    "status": "accepted",
                    "message": "If the account exists, a code will be sent.",
                }

            recent = conn.execute("""
                SELECT phone
                FROM wolfgram_otp
                WHERE phone = %s
                  AND sent_at > NOW() - INTERVAL '60 seconds'
            """, (phone,)).fetchone()

            if recent:
                return {
                    "status": "accepted",
                    "message": "If the account exists, a code will be sent.",
                }

            code = f"{secrets.randbelow(1000000):06d}"
                        code_hash = make_code_hash(phone, code)

            conn.execute("""
                INSERT INTO wolfgram_otp
                    (phone, code_hash, expires_at, attempts, sent_at)
                VALUES (
                    %s,
                    %s,
                    NOW() + INTERVAL '5 minutes',
                    0,
                    NOW()
                )
                ON CONFLICT (phone)
                DO UPDATE SET
                    code_hash = EXCLUDED.code_hash,
                    expires_at = EXCLUDED.expires_at,
                    attempts = 0,
                    sent_at = NOW()
            """, (phone, code_hash))

            telegram_id = user["telegram_id"]

        try:
            send_telegram_message(
                telegram_id,
                f"🐺 WolfGram\n\nТвой код входа: {code}\n\nКод действует 5 минут."
@app.get("/internal/numbers/my")
def my_number(
    telegram_id: int,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    if telegram_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid Telegram ID",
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
            "country": result["country"],
        }

    except Exception:
        logger.exception("Could not retrieve WolfGram number")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )


@app.post("/auth/request-code")
def request_login_code(data: LoginRequest):
    phone = data.phone.strip()

    if not phone or len(phone) > 40:
        raise HTTPException(
            status_code=400,
            detail="Invalid phone",
        )

    try:
        with get_connection() as conn:
            user = conn.execute("""
                SELECT telegram_id
                FROM wolfgram_numbers
                WHERE phone = %s
            """, (phone,)).fetchone()

            # Не раскрываем, зарегистрирован ли такой номер.
            if not user or not user["telegram_id"]:
                return {
                    "status": "accepted",
                    "message": "If the account exists, a code will be sent.",
                }

            recent = conn.execute("""
                SELECT phone
                FROM wolfgram_otp
                WHERE phone = %s
                  AND sent_at > NOW() - INTERVAL '60 seconds'
            """, (phone,)).fetchone()

            if recent:
                return {
                    "status": "accepted",
                    "message": "If the account exists, a code will be sent.",
                }

            code = f"{secrets.randbelow(1000000):06d}"
            code_hash = make_code_hash(phone, code)

            conn.execute("""
                INSERT INTO wolfgram_otp
                    (phone, code_hash, expires_at, attempts, sent_at)
                VALUES (
                    %s,
                    %s,
                    NOW() + INTERVAL '5 minutes',
                    0,
                    NOW()
                )
                ON CONFLICT (phone)
                DO UPDATE SET
                    code_hash = EXCLUDED.code_hash,
                    expires_at = EXCLUDED.expires_at,
                    attempts = 0,
                    sent_at = NOW()
            """, (phone, code_hash))

            telegram_id = user["telegram_id"]

        try:
            send_telegram_message(
                telegram_id,
                f"🐺 WolfGram\n\nТвой код входа: {code}\n\nКод действует 5 минут."
            )
        except Exception:
            logger.exception("Could not send login code")
            raise HTTPException(
                status_code=503,
                detail="Could not send login code",
            )

        return {
            "status": "code_sent",
            "message": "Login code sent to Telegram",
        }

    except HTTPException:
        raise
    except Exception:
        logger.exception("Could not create login code")
        raise HTTPException(
            status_code=503,
            detail="Could not create login code",
        )


@app.post("/auth/verify-code")
def verify_login_code(data: VerifyCodeRequest):
    phone = data.phone.strip()
    code = data.code.strip()

    if not phone or len(phone) > 40:
        raise HTTPException(
            status_code=400,
            detail="Invalid phone",
        )

    if len(code) != 6 or not code.isdigit():
        raise HTTPException(
            status_code=400,
            detail="Invalid code",
        )

    error = None
    session_token = None

    try:
        with get_connection() as conn:
            challenge = conn.execute("""
                SELECT code_hash, expires_at, attempts
                FROM wolfgram_otp
                WHERE phone = %s
                FOR UPDATE
            """, (phone,)).fetchone()

            if not challenge:
                error = "Invalid or expired code"

            elif challenge["expires_at"] <= conn.execute(
                "SELECT NOW() AS current_time"
            ).fetchone()["current_time"]:
                conn.execute("""
                    DELETE FROM wolfgram_otp
                    WHERE phone = %s
                """, (phone,))
                error = "Invalid or expired code"

            elif challenge["attempts"] >= OTP_MAX_ATTEMPTS:
                conn.execute("""
                    DELETE FROM wolfgram_otp
                    WHERE phone = %s
                """, (phone,))
                error = "Too many attempts"

            elif not hmac.compare_digest(
                challenge["code_hash"],
                make_code_hash(phone, code),
            ):
                conn.execute("""
                    UPDATE wolfgram_otp
                    SET attempts = attempts + 1
                    WHERE phone = %s
                """, (phone,))
                error = "Invalid or expired code"

            else:
                conn.execute("""
                    DELETE FROM wolfgram_otp
                    WHERE phone = %s
                """, (phone,))

                session_token = secrets.token_urlsafe(32)

                token_hash = hashlib.sha256(
                    session_token.encode("utf-8")
                ).hexdigest()

                conn.execute("""
                    INSERT INTO wolfgram_sessions
                        (phone, token_hash, expires_at)
                    VALUES (
                        %s,
                        %s,
                        NOW() + INTERVAL '30 days'
                    )
                """, (phone, token_hash))

        if error:
            raise HTTPException(
                status_code=400,
                detail=error,
            )

        return {
            "status": "authenticated",
            "session_token": session_token,
            "expires_in": SESSION_LIFETIME_DAYS * 86400,
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Code verification failed")
        raise HTTPException(
            status_code=503,
            detail="Could not verify code",
        )            conn.execute("""
                DELETE FROM wolfgram_otp
                WHERE phone = %s
            """, (phone,))

            session_token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(
                session_token.encode("utf-8")
            ).hexdigest()

            conn.execute("""
                INSERT INTO wolfgram_sessions
                    (phone, token_hash, expires_at)
                VALUES (
                    %s,
                    %s,
                    NOW() + INTERVAL '30 days'
                )
            """, (phone, token_hash))

        return {
            "status": "authenticated",
            "session_token": session_token,
            "expires_in": SESSION_LIFETIME_DAYS * 24 * 60 * 60,
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Code verification failed")
        raise HTTPException(
            status_code=503,
            detail="Could not verify code",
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
            detail="Database unavailable",
        )


# ==============================
# WOLFGRAM STORE
# ==============================

from fastapi import Body
from typing import Optional


STORE_PRODUCTS = {
    "888_long": {
        "name": "Длинный номер +888",
        "price": 25,
    },
    "888_short": {
        "name": "Короткий номер +888",
        "price": 40,
    },
    "number_1": {
        "name": "Номер +1 (США)",
        "price": 8,
    },
    "skam": {
        "name": "Метка SKAM",
        "price": 15,
    },
    "major": {
        "name": "Метка MAJOR",
        "price": 25,
    },
    "custom_7": {
        "name": "Свой номер +7",
        "price": 25,
    },
    "custom_380": {
        "name": "Свой номер +380",
        "price": 25,
    },
}


class StoreOrderRequest(BaseModel):
    telegram_id: int
    product_code: str
    custom_phone: Optional[str] = None


class StorePaymentRequest(BaseModel):
    order_id: int
    telegram_payment_charge_id: str


def create_store_tables():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_store_orders (
                id BIGSERIAL PRIMARY KEY,
                telegram_id BIGINT NOT NULL,
                product_code VARCHAR(50) NOT NULL,
                product_name VARCHAR(100) NOT NULL,
                price INTEGER NOT NULL,
                custom_phone VARCHAR(40),
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                telegram_payment_charge_id VARCHAR(255) UNIQUE,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                paid_at TIMESTAMPTZ
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_store_profiles (
                telegram_id BIGINT PRIMARY KEY,
                skam BOOLEAN NOT NULL DEFAULT FALSE,
                major BOOLEAN NOT NULL DEFAULT FALSE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS wolfgram_store_numbers (
                id BIGSERIAL PRIMARY KEY,
                phone VARCHAR(40) UNIQUE NOT NULL,
                telegram_id BIGINT NOT NULL,
                product_code VARCHAR(50) NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)


@app.on_event("startup")
def initialize_store():
    if DATABASE_URL:
        create_store_tables()
        logger.info("WolfGram store initialized")


@app.get("/store/products")
def store_products():
    return {
        "products": [
            {
                "code": code,
                "name": item["name"],
                "price": item["price"],
                "currency": "XTR",
            }
            for code, item in STORE_PRODUCTS.items()
        ]
    }


@app.post("/internal/store/orders")
def create_store_order(
    data: StoreOrderRequest,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    if data.telegram_id <= 0:
        raise HTTPException(400, "Invalid Telegram ID")

    product = STORE_PRODUCTS.get(data.product_code)

    if not product:
        raise HTTPException(400, "Unknown product")

    custom_phone = None

    if data.product_code in ("custom_7", "custom_380"):
        custom_phone = (data.custom_phone or "").strip()

        if not custom_phone.startswith(
            "+7" if data.product_code == "custom_7" else "+380"
        ):
            raise HTTPException(400, "Invalid phone prefix")

        digits = custom_phone[1:]

        if not digits.isdigit() or not 8 <= len(digits) <= 15:
            raise HTTPException(400, "Invalid phone format")

        with get_connection() as conn:
            exists = conn.execute("""
                SELECT 1 FROM wolfgram_numbers
                WHERE phone = %s
                UNION
                SELECT 1 FROM wolfgram_store_numbers
                WHERE phone = %s
            """, (custom_phone, custom_phone)).fetchone()

        if exists:
            raise HTTPException(409, "Number already occupied")

    try:
        with get_connection() as conn:
            order = conn.execute("""
                INSERT INTO wolfgram_store_orders
                    (telegram_id, product_code, product_name,
                     price, custom_phone)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
            """, (
                data.telegram_id,
                data.product_code,
                product["name"],
                product["price"],
                custom_phone,
            )).fetchone()

        return {
            "status": "created",
            "order_id": order["id"],
            "product": product["name"],
            "price": product["price"],
            "currency": "XTR",
        }

    except HTTPException:
        raise
    except Exception:
        logger.exception("Store order creation failed")
        raise HTTPException(503, "Could not create order")


@app.post("/internal/store/confirm-payment")
def confirm_store_payment(
    data: StorePaymentRequest,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    if not data.telegram_payment_charge_id:
        raise HTTPException(400, "Missing payment ID")

    try:
        with get_connection() as conn:
            order = conn.execute("""
                SELECT *
                FROM wolfgram_store_orders
                WHERE id = %s
                FOR UPDATE
            """, (data.order_id,)).fetchone()

            if not order:
                raise HTTPException(404, "Order not found")

            if order["status"] == "paid":
                return {"status": "already_paid"}

            if order["status"] != "pending":
                raise HTTPException(400, "Invalid order status")

            conn.execute("""
                UPDATE wolfgram_store_orders
                SET status = 'paid',
                    telegram_payment_charge_id = %s,
                    paid_at = NOW()
                WHERE id = %s
            """, (
                data.telegram_payment_charge_id,
                data.order_id,
            ))

            if order["product_code"] == "skam":
                conn.execute("""
                    INSERT INTO wolfgram_store_profiles
                        (telegram_id, skam)
                    VALUES (%s, TRUE)
                    ON CONFLICT (telegram_id)
                    DO UPDATE SET skam = TRUE
                """, (order["telegram_id"],))

            elif order["product_code"] == "major":
                conn.execute("""
                    INSERT INTO wolfgram_store_profiles
                        (telegram_id, major)
                    VALUES (%s, TRUE)
                    ON CONFLICT (telegram_id)
                    DO UPDATE SET major = TRUE
                """, (order["telegram_id"],))

        return {
            "status": "paid",
            "product": order["product_name"],
        }

    except HTTPException:
        raise
    except Exception:
        logger.exception("Store payment confirmation failed")
        raise HTTPException(503, "Could not confirm payment")


@app.get("/internal/store/profile")
def store_profile(
    telegram_id: int,
    x_wolfgram_secret: str = Header(default=""),
):
    verify_secret(x_wolfgram_secret)

    with get_connection() as conn:
        profile = conn.execute("""
            SELECT skam, major
            FROM wolfgram_store_profiles
            WHERE telegram_id = %s
        """, (telegram_id,)).fetchone()

    if not profile:
        return {"skam": False, "major": False}

    return {
        "skam": profile["skam"],
        "major": profile["major"],
    }
