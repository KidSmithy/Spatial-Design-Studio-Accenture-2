"""
Send flag updates and claim reviews made on the dashboard to the site's RTOs on Telegram.

Uses the Bot API directly with TELEGRAM_BOT_TOKEN, so it works whether the bot itself is running by
polling (on someone's PC) or by webhook (inside this server). Each message is logged to audit_log
like the bot's own replies. A failed send is logged and skipped; it never fails the dashboard action.
"""
import asyncio
import logging
from typing import List, Sequence, Tuple

from telegram import Bot
from telegram.constants import ParseMode
from telegram.request import HTTPXRequest

from backend.config import settings
from backend.services.flag_service import Notice
from backend.services.site_store import SiteStore
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot.app import keyboard
from backend.telegram_bot.logic import Outgoing, notice_message

log = logging.getLogger(__name__)


async def push(store: SiteStore, notices: Sequence[Notice]) -> List[int]:
    """Flag updates. Returns the chat ids that received the message."""
    return await send(store, [(notice_message(n), {"flag_id": n.flag["id"]}) for n in notices], "flag_update")


async def push_claim(store: SiteStore, site: dict, claim) -> List[int]:
    """A claim review made on the dashboard, to every active Lead RTO of the site."""
    text = fmt.claim_notice(site["name"], claim)
    button = [[("💰 Open claim", f"finance {site['id']} {claim.month}")]]
    rtos = await asyncio.to_thread(store.list_lead_rtos, site["id"])
    messages = [(Outgoing(x["telegram_user_id"], text, site["id"], buttons=button), {"month": claim.month})
                for x in rtos]
    return await send(store, messages, "claim_review")


async def send(store: SiteStore, messages: Sequence[Tuple[Outgoing, dict]], command: str) -> List[int]:
    """Any messages, each with extra audit payload. Returns the chat ids that received them."""
    if not messages or not settings.TELEGRAM_BOT_TOKEN:
        return []
    sent = []
    bot = Bot(settings.TELEGRAM_BOT_TOKEN, request=HTTPXRequest(connect_timeout=10, read_timeout=15))
    async with bot:
        for out, extra in messages:
            row = await asyncio.to_thread(store.append_audit, {"site_id": out.site_id, "telegram_user_id": None, "chat_id": out.chat_id,
                                      "direction": "out", "command": command, "text": out.text,
                                      "payload": {**extra, "source": "dashboard"}})
            try:
                await bot.send_message(out.chat_id, out.text, parse_mode=ParseMode.HTML,
                                       reply_markup=keyboard(out.buttons), disable_web_page_preview=True)
                sent.append(out.chat_id)
            except Exception as exc:
                log.warning("%s to %s failed: %s", command, out.chat_id, exc)
                await asyncio.to_thread(store.append_audit, {"site_id": out.site_id, "telegram_user_id": None, "chat_id": out.chat_id,
                                    "direction": "out", "command": "send_failed",
                                    "text": f"Delivery of log #{row['id']} failed: {exc}",
                                    "payload": {"failed_audit_id": row["id"], "error": type(exc).__name__}})
    return sent
