
import os
import logging
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("WOLFGRAM_BOT_TOKEN")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    await update.message.reply_text(
        f"🐺 Добро пожаловать в WolfGram, {user.first_name}!\n\n"
        "Здесь будет управление твоим аккаунтом WolfGram.\n\n"
        "Скоро ты сможешь:\n"
        "📱 Получить виртуальный номер\n"
        "🔐 Подтвердить вход в WolfGram\n"
        "🛒 Посетить магазин номеров\n\n"
        "WolfGram только начинает работу!"
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Твой Telegram ID: {update.effective_user.id}"
    )


def main():
    if not BOT_TOKEN:
        raise RuntimeError("Не задан WOLFGRAM_BOT_TOKEN")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myid", myid))

    print("WolfGram bot started!")
    app.run_polling()


if __name__ == "__main__":
    main()
