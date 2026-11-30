"""
Send flag updates made on the dashboard to the site's RTOs on Telegram.

Uses the Bot API directly with TELEGRAM_BOT_TOKEN, so it works whether the bot itself is running by
polling (on someone's PC) or by webhook (inside this server). Each message is logged to audit_log
like the bot's own replies. A failed send is logged and skipped; it never fails the dashboard action.
"""
import asyncio
import logging
from typing import List, Sequence

from telegram import Bot
from telegram.constants import ParseMode
from telegram.request import HTTPXRequest

from backend.config import settings
from backend.services.flag_service import Notice
from backend.services.site_store import SiteStore
from backend.telegram_bot.app import keyboard
from backend.telegram_bot.logic import notice_message

log = logging.getLogger(__name__)


async def push(store: SiteStore, notices: Sequence[Notice]) -> List[int]:
    """Returns the chat ids that received the message."""
    if not notices or not settings.TELEGRAM_BOT_TOKEN:
        return []
    sent = []
    bot = Bot(settings.TELEGRAM_BOT_TOKEN, request=HTTPXRequest(connect_timeout=10, read_timeout=15))
    async with bot:
        for n in notices:
            out = notice_message(n)
            row = await asyncio.to_thread(store.append_audit, {"site_id": out.site_id, "telegram_user_id": None, "chat_id": out.chat_id,
                                      "direction": "out", "command": "flag_update", "text": out.text,
                                      "payload": {"flag_id": n.flag["id"], "source": "dashboard"}})
            try:
                await bot.send_message(out.chat_id, out.text, parse_mode=ParseMode.HTML,
                                       reply_markup=keyboard(out.buttons), disable_web_page_preview=True)
                sent.append(out.chat_id)
            except Exception as exc:
                log.warning("Flag update to %s failed: %s", out.chat_id, exc)
                await asyncio.to_thread(store.append_audit, {"site_id": out.site_id, "telegram_user_id": None, "chat_id": out.chat_id,
                                    "direction": "out", "command": "send_failed",
                                    "text": f"Delivery of log #{row['id']} failed: {exc}",
                                    "payload": {"failed_audit_id": row["id"], "error": type(exc).__name__}})
    return sent
