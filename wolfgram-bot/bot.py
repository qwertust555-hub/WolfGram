
import os
import logging

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("WOLFGRAM_BOT_TOKEN")
WEBHOOK_PATH = os.getenv("WOLFGRAM_WEBHOOK_PATH")
WEBHOOK_SECRET = os.getenv("WOLFGRAM_WEBHOOK_SECRET")
PORT = int(os.getenv("PORT", "10000"))
EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    await update.message.reply_text(
        f"🐺 Добро пожаловать в WolfGram, {user.first_name}!\n\n"
        "Здесь будет управление твоим аккаунтом WolfGram.\n\n"
        "📱 Получение виртуального номера\n"
        "🔐 Подтверждение входа\n"
        "🛒 Магазин номеров\n\n"
        "WolfGram только начинает работу!"
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


def main():
    if not all([BOT_TOKEN, WEBHOOK_PATH, WEBHOOK_SECRET, EXTERNAL_URL]):
        raise RuntimeError("Не заданы обязательные переменные окружения")

    if not WEBHOOK_SECRET.replace("_", "").replace("-", "").isalnum():
        raise RuntimeError("Неверный формат WOLFGRAM_WEBHOOK_SECRET")

    if not 1 <= len(WEBHOOK_SECRET) <= 256:
        raise RuntimeError("Неверная длина WOLFGRAM_WEBHOOK_SECRET")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))

    logger.info("Запуск WolfGram через webhook")

    app.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=WEBHOOK_PATH,
        webhook_url=f"{EXTERNAL_URL.rstrip('/')}/{WEBHOOK_PATH}",
        secret_token=WEBHOOK_SECRET,
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
