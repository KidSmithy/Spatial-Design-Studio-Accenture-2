"""
python-telegram-bot adapter around BotLogic.

- Private chats only. If the bot is added to a group or channel it says so and leaves; messages
  outside private chats are ignored.
- Every inbound private message (text, command, photo caption) and every reply is written to
  audit_log, a query log of who asked what and what they were told. Rows are never edited (the
  table is append-only); a failed delivery adds a second 'out' row.
- Commands run BotLogic in a worker thread (the Supabase client is synchronous).
- Plain text gets a Gemini answer grounded in that site's stored data only.

Run modes: polling for local development (backend/telegram_bot/run_polling.py) or webhook inside
FastAPI (BotRuntime started in backend/main.py's lifespan when PUBLIC_BASE_URL is set).
"""
import asyncio
import logging
import re
from typing import Optional

from telegram import BotCommand, Update
from telegram.constants import ChatType, ParseMode
from telegram.ext import Application, ApplicationBuilder, ChatMemberHandler, ContextTypes, MessageHandler, TypeHandler, filters

from backend.services.site_store import SiteStore, site_store
from backend.services.summary_service import SummaryService, summary_service
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot import qa
from backend.telegram_bot.logic import BotError, BotLogic, Sender

log = logging.getLogger(__name__)
MAX_LEN = 4000  # Telegram's limit is 4096

# The command menu shown next to the message box in Telegram.
COMMANDS = [
    ("status", "Latest progress, confidence and flags"),
    ("week", "One week's summary, e.g. /week 4"),
    ("compare", "What changed, e.g. /compare 2 6"),
    ("payment", "Quantity x rate = amount, e.g. /payment 4"),
    ("flags", "Open flags for a site"),
    ("sites", "Your sites"),
    ("flag", "File an on-site report, e.g. /flag z3 message"),
    ("help", "How to use this bot"),
]


def _command_of(text: str) -> Optional[str]:
    m = re.match(r"^/([A-Za-z_]+)(@\w+)?", text or "")
    return m.group(1).lower() if m else None


class BotRuntime:
    def __init__(self, token: str, store: SiteStore = site_store, summaries: SummaryService = summary_service,
                 webhook: bool = False):
        self.store = store
        self.summaries = summaries
        self.logic = BotLogic(store, summaries)
        builder = ApplicationBuilder().token(token).post_init(self._register_commands)
        if webhook:
            builder = builder.updater(None)
        self.application: Application = builder.build()
        a = self.application
        private = filters.ChatType.PRIVATE
        a.add_handler(TypeHandler(Update, self.log_inbound), group=-1)
        a.add_handler(MessageHandler(private & filters.PHOTO & filters.CaptionRegex(r"^/flag"), self.on_photo_flag))
        a.add_handler(MessageHandler(private & filters.COMMAND, self.on_command))
        a.add_handler(MessageHandler(private & filters.TEXT & ~filters.COMMAND, self.on_text))
        a.add_handler(ChatMemberHandler(self.on_added_to_group, ChatMemberHandler.MY_CHAT_MEMBER))
        a.add_error_handler(self.on_error)

    # ---- lifecycle (webhook mode) -----------------------------------------------------------
    async def start(self) -> None:
        await self.application.initialize()
        await self._register_commands(self.application)
        await self.application.start()

    async def stop(self) -> None:
        await self.application.stop()
        await self.application.shutdown()

    async def process_json(self, data: dict) -> None:
        await self.application.process_update(Update.de_json(data, self.application.bot))

    async def _register_commands(self, application: Application) -> None:
        try:
            await application.bot.set_my_commands([BotCommand(c, d) for c, d in COMMANDS])
        except Exception:
            log.warning("Could not set the bot's command menu", exc_info=True)

    # ---- query log ---------------------------------------------------------------------------
    def _site_for_user(self, user_id: int) -> Optional[str]:
        last = self.logic.last_site.get(user_id)
        if last:
            return last
        sites = self.store.tg_user_sites(user_id)
        return sites[0] if len(sites) == 1 else None

    async def log_inbound(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
        if msg is None or chat is None or user is None or chat.type != ChatType.PRIVATE:
            return  # groups and channels are not served, so not logged
        text = msg.text or msg.caption or ""
        row = {
            "telegram_user_id": user.id, "chat_id": chat.id, "direction": "in",
            "command": _command_of(text), "text": text or None,
            "payload": {"message_id": msg.message_id, "chat_type": chat.type,
                        "from_name": user.full_name, "from_username": user.username,
                        "has_photo": bool(msg.photo), "date": msg.date.isoformat() if msg.date else None},
        }

        def write():
            row["site_id"] = self._site_for_user(user.id)
            return self.store.append_audit(row)
        try:
            await asyncio.to_thread(write)
        except Exception:
            log.exception("Could not write inbound message to the query log")

    async def send(self, chat_id: int, text: str, site_id: Optional[str], command: Optional[str] = None,
                   reply_to: Optional[int] = None) -> None:
        if len(text) > MAX_LEN:
            text = text[:MAX_LEN] + "\n… (cut short; see the dashboard)"
        row = await asyncio.to_thread(self.store.append_audit, {
            "site_id": site_id, "telegram_user_id": None, "chat_id": chat_id, "direction": "out",
            "command": command, "text": text, "payload": {"reply_to_message_id": reply_to}})
        try:
            await self.application.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML,
                                                    reply_to_message_id=reply_to, disable_web_page_preview=True)
        except Exception as exc:
            log.warning("Sending log #%s to %s failed: %s", row["id"], chat_id, exc)
            await asyncio.to_thread(self.store.append_audit, {
                "site_id": site_id, "telegram_user_id": None, "chat_id": chat_id, "direction": "out",
                "command": "send_failed", "text": f"Delivery of log #{row['id']} failed: {exc}",
                "payload": {"failed_audit_id": row["id"], "error": type(exc).__name__}})

    async def _deliver(self, update: Update, result, command: Optional[str]) -> None:
        msg = update.effective_message
        if result.reply:
            await self.send(msg.chat_id, result.reply, result.site_id, command, reply_to=msg.message_id)
        for out in result.notify:   # e.g. "you are approved" to another user
            await self.send(out.chat_id, out.text, out.site_id or result.site_id, command)

    @staticmethod
    def _sender(update: Update) -> Sender:
        u, c = update.effective_user, update.effective_chat
        return Sender(user_id=u.id, name=u.full_name, username=u.username, chat_id=c.id, chat_type=c.type)

    # ---- handlers -----------------------------------------------------------------------------
    async def on_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if update.effective_user is None:
            return
        command = _command_of(msg.text)
        result = await asyncio.to_thread(self.logic.handle, self._sender(update), command, msg.text.split()[1:])
        await self._deliver(update, result, command)

    async def on_photo_flag(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        photo = await (await msg.photo[-1].get_file()).download_as_bytearray()
        result = await asyncio.to_thread(self.logic.handle, self._sender(update), "flag",
                                         msg.caption.split()[1:], bytes(photo))
        await self._deliver(update, result, "flag")

    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if update.effective_user is None or not msg.text:
            return
        question = msg.text.strip()
        try:
            _, site = await asyncio.to_thread(self.logic.site_for_question, self._sender(update), question)
        except BotError as exc:
            await self.send(msg.chat_id, f"⚠️ {exc}", None, "ask", reply_to=msg.message_id)
            return
        await context.bot.send_chat_action(msg.chat_id, "typing")
        text = await qa.answer(self.summaries, site["id"], question)
        await self.send(msg.chat_id, f"🤖 <b>{fmt.e(site['name'])}</b>\n{fmt.e(text)}\n"
                                     f"<i>Answered from stored measurements only.</i>",
                        site["id"], "ask", reply_to=msg.message_id)

    async def on_added_to_group(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Groups and channels are not supported: explain once, then leave."""
        change = update.my_chat_member
        if change is None or change.chat.type == ChatType.PRIVATE:
            return
        if change.new_chat_member.status not in ("member", "administrator"):
            return
        chat = change.chat
        try:
            if chat.type != ChatType.CHANNEL:
                await context.bot.send_message(
                    chat.id, f"👋 I only answer in a private chat. Open @{context.bot.username} and send /start. "
                             "Leaving this chat now.")
            await context.bot.leave_chat(chat.id)
        except Exception:
            log.warning("Could not leave chat %s", chat.id, exc_info=True)

    async def on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("Bot handler failed", exc_info=context.error)
        if isinstance(update, Update) and update.effective_chat and update.effective_chat.type == ChatType.PRIVATE:
            try:
                await self.send(update.effective_chat.id,
                                "⚠️ Something went wrong handling that. It has been logged; please try again.",
                                None, "error")
            except Exception:
                log.exception("Could not report the error to the chat")
