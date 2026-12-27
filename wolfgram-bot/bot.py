
import os
import logging

import httpx
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("wolfgram-bot")

BOT_TOKEN = os.getenv("WOLFGRAM_BOT_TOKEN")
WEBHOOK_PATH = os.getenv("WOLFGRAM_WEBHOOK_PATH")
WEBHOOK_SECRET = os.getenv("WOLFGRAM_WEBHOOK_SECRET")
API_URL = os.getenv("WOLFGRAM_API_URL", "").rstrip("/")
INTERNAL_SECRET = os.getenv("WOLFGRAM_INTERNAL_SECRET")

PORT = int(os.getenv("PORT", "10000"))
EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not context.args:
        await update.message.reply_text(
            f"🐺 Добро пожаловать в WolfGram, {user.first_name}!\n\n"
            "Здесь проходит подтверждение регистрации WolfGram.\n\n"
            "Чтобы зарегистрироваться, начни процесс в приложении "
            "WolfGram и перейди по полученной ссылке."
        )
        return

    start_token = context.args[0]

    if len(start_token) > 200:
        await update.message.reply_text(
            "❌ Недействительная регистрационная ссылка."
        )
        return

    if not API_URL or not INTERNAL_SECRET:
        logger.error("API settings are missing")
        await update.message.reply_text(
            "⚠️ Сервер временно недоступен. Попробуй позже."
        )
        return

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{API_URL}/internal/telegram/link",
                headers={
                    "X-Wolfgram-Secret": INTERNAL_SECRET
                },
                json={
                    "start_token": start_token,
                    "telegram_id": user.id
                }
            )

        if response.status_code == 400:
            await update.message.reply_text(
                "❌ Ссылка устарела или недействительна. "
                "Начни регистрацию заново в WolfGram."
            )
            return

        if response.status_code == 409:
            await update.message.reply_text(
                "⚠️ Этот Telegram-аккаунт уже зарегистрирован."
            )
            return

        response.raise_for_status()
        result = response.json()

        await update.message.reply_text(
            "🐺 Регистрация WolfGram началась!\n\n"
            f"📱 Твой виртуальный номер: {result['phone']}\n\n"
            f"🔐 Код подтверждения: {result['code']}\n\n"
            "Введи этот код в приложении WolfGram.\n"
            "⏳ Код действителен 5 минут."
        )

    except httpx.HTTPStatusError:
        logger.exception("WolfGram API returned an error")
        await update.message.reply_text(
            "⚠️ Не удалось начать регистрацию. Попробуй позже."
        )

    except Exception:
        logger.exception("Could not contact WolfGram API")
        await update.message.reply_text(
            "⚠️ Сервер временно недоступен. Попробуй позже."
        )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


def main():
    required = [
        BOT_TOKEN,
        WEBHOOK_PATH,
        WEBHOOK_SECRET,
        EXTERNAL_URL,
        API_URL,
        INTERNAL_SECRET,
    ]

    if not all(required):
        raise RuntimeError(
            "Не заданы обязательные переменные окружения"
        )

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))

    logger.info("Запуск WolfGram через webhook")

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=f"{EXTERNAL_URL}/{WEBHOOK_PATH}",
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
