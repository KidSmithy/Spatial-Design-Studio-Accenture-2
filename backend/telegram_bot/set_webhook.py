"""
Point Telegram at the hosted backend (or remove / inspect that).

    python -m backend.telegram_bot.set_webhook           # set: PUBLIC_BASE_URL/telegram/webhook/<secret>
    python -m backend.telegram_bot.set_webhook --info    # show what Telegram has
    python -m backend.telegram_bot.set_webhook --delete  # remove it (needed before local polling)

Uses TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET and PUBLIC_BASE_URL from .env. The secret is sent
both in the URL path and as secret_token, which Telegram returns in X-Telegram-Bot-Api-Secret-Token.
The secret itself is never printed.
"""
import argparse
import asyncio
import re
import sys

from telegram import Bot, Update

from backend.config import settings


async def run(args) -> int:
    missing = [n for n in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "PUBLIC_BASE_URL") if not getattr(settings, n)]
    if missing and not (args.info or args.delete):
        print(f"Set {', '.join(missing)} in .env first.")
        return 1
    secret = settings.TELEGRAM_WEBHOOK_SECRET
    if secret and not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret):
        print("TELEGRAM_WEBHOOK_SECRET may only contain letters, digits, _ and - (Telegram's rule).")
        return 1
    async with Bot(settings.TELEGRAM_BOT_TOKEN) as bot:
        if args.delete:
            await bot.delete_webhook()
            print("Webhook removed.")
        elif not args.info:
            url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/telegram/webhook/{secret}"
            await bot.set_webhook(url=url, secret_token=secret, allowed_updates=Update.ALL_TYPES)
            print(f"Webhook set to {settings.PUBLIC_BASE_URL.rstrip('/')}/telegram/webhook/<secret>")
        info = await bot.get_webhook_info()
        shown = re.sub(r"/telegram/webhook/.*$", "/telegram/webhook/<secret>", info.url or "")
        print(f"Telegram reports: url={shown or '(none)'}, pending updates={info.pending_update_count}, "
              f"last error={info.last_error_message or 'none'}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Set, inspect or delete the Telegram webhook.")
    p.add_argument("--info", action="store_true")
    p.add_argument("--delete", action="store_true")
    return asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
