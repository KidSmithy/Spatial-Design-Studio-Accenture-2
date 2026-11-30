"""
Local development: run the bot with long polling (no public URL needed).

    python -m backend.telegram_bot.run_polling

Stop with Ctrl+C. Polling and a webhook cannot run at the same time: starting this removes any
webhook that is set (re-run backend/telegram_bot/set_webhook.py afterwards for the hosted bot).
"""
import logging
import sys

from telegram import Update

from backend.config import settings
from backend.telegram_bot.app import BotRuntime


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not settings.TELEGRAM_BOT_TOKEN:
        print("TELEGRAM_BOT_TOKEN is not set in .env (get one from @BotFather).")
        return 1
    runtime = BotRuntime(settings.TELEGRAM_BOT_TOKEN)
    print("Bot running with long polling. Press Ctrl+C to stop.", flush=True)
    runtime.application.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
