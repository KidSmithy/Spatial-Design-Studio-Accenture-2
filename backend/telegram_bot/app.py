"""
python-telegram-bot adapter around BotLogic.

- Every inbound message (text, command, photo caption) is written to audit_log first (direction 'in').
- Every outbound message is written to audit_log before it is sent (direction 'out'), and ends with
  "Logged to audit trail #<id>". If Telegram then refuses it, a second 'out' row records the failure;
  rows are never edited (the table is append-only).
- Commands run BotLogic in a worker thread (the Supabase client is synchronous).
- Plain text gets a Gemini answer in a private chat, or in a group when the bot is @mentioned or
  replied to. Other group chatter is still logged, but not answered.

Run modes: polling for local development (backend/telegram_bot/run_polling.py) or webhook inside
FastAPI (BotRuntime started in backend/main.py's lifespan when PUBLIC_BASE_URL is set).
"""
import asyncio
import logging
import re
from typing import Optional

from telegram import Update
from telegram.constants import ChatType, ParseMode
from telegram.ext import Application, ApplicationBuilder, ChatMemberHandler, ContextTypes, MessageHandler, TypeHandler, filters

from backend.services.site_store import SiteStore, site_store
from backend.services.summary_service import SummaryService, summary_service
from backend.telegram_bot import formatting as fmt
from backend.telegram_bot import qa
from backend.telegram_bot.logic import BotError, BotLogic, Outgoing, Sender

log = logging.getLogger(__name__)
MAX_LEN = 4000  # Telegram's limit is 4096; leave room for the audit footer


def _command_of(text: str) -> Optional[str]:
    m = re.match(r"^/([A-Za-z_]+)(@\w+)?", text or "")
    return m.group(1).lower() if m else None


class BotRuntime:
    def __init__(self, token: str, store: SiteStore = site_store, summaries: SummaryService = summary_service,
                 webhook: bool = False):
        self.store = store
        self.summaries = summaries
        self.logic = BotLogic(store, summaries)
        builder = ApplicationBuilder().token(token)
        if webhook:
            builder = builder.updater(None)
        self.application: Application = builder.build()
        a = self.application
        a.add_handler(TypeHandler(Update, self.log_inbound), group=-1)
        a.add_handler(MessageHandler(filters.PHOTO & filters.CaptionRegex(r"^/flag"), self.on_photo_flag))
        a.add_handler(MessageHandler(filters.COMMAND, self.on_command))
        a.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text))
        a.add_handler(ChatMemberHandler(self.on_added_to_group, ChatMemberHandler.MY_CHAT_MEMBER))
        a.add_error_handler(self.on_error)

    # ---- lifecycle (webhook mode) -----------------------------------------------------------
    async def start(self) -> None:
        await self.application.initialize()
        await self.application.start()

    async def stop(self) -> None:
        await self.application.stop()
        await self.application.shutdown()

    async def process_json(self, data: dict) -> None:
        await self.application.process_update(Update.de_json(data, self.application.bot))

    # ---- audit -------------------------------------------------------------------------------
    def _site_for_chat(self, chat_id: int, user_id: Optional[int]) -> Optional[str]:
        linked = self.store.site_by_chat(chat_id)
        if linked:
            return linked["id"]
        if user_id is not None:
            sites = self.store.tg_user_sites(user_id)
            if len(sites) == 1:
                return sites[0]
        return None

    async def log_inbound(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.effective_message
        if msg is None or update.effective_chat is None:
            return
        text = msg.text or msg.caption or ""
        user = update.effective_user
        chat = update.effective_chat
        row = {
            "telegram_user_id": user.id if user else None, "chat_id": chat.id, "direction": "in",
            "command": _command_of(text), "text": text or None,
            "payload": {"message_id": msg.message_id, "chat_type": chat.type, "chat_title": chat.title,
                        "from_name": user.full_name if user else None, "from_username": user.username if user else None,
                        "has_photo": bool(msg.photo), "date": msg.date.isoformat() if msg.date else None},
        }

        def write():
            row["site_id"] = self._site_for_chat(chat.id, user.id if user else None)
            return self.store.append_audit(row)
        try:
            await asyncio.to_thread(write)
        except Exception:
            log.exception("Could not write inbound message to the audit log")

    async def send(self, chat_id: int, text: str, site_id: Optional[str], command: Optional[str] = None,
                   reply_to: Optional[int] = None) -> None:
        if len(text) > MAX_LEN:
            text = text[:MAX_LEN] + "\n… (cut short; see the dashboard)"
        row = await asyncio.to_thread(self.store.append_audit, {
            "site_id": site_id, "telegram_user_id": None, "chat_id": chat_id, "direction": "out",
            "command": command, "text": text, "payload": {"reply_to_message_id": reply_to}})
        body = f"{text}\n—\n<i>Logged to audit trail #{row['id']}</i>"
        try:
            await self.application.bot.send_message(chat_id, body, parse_mode=ParseMode.HTML,
                                                    reply_to_message_id=reply_to, disable_web_page_preview=True)
        except Exception as exc:
            log.warning("Sending audit #%s to %s failed: %s", row["id"], chat_id, exc)
            await asyncio.to_thread(self.store.append_audit, {
                "site_id": site_id, "telegram_user_id": None, "chat_id": chat_id, "direction": "out",
                "command": "send_failed", "text": f"Delivery of audit #{row['id']} failed: {exc}",
                "payload": {"failed_audit_id": row["id"], "error": type(exc).__name__}})

    async def _deliver(self, update: Update, result, command: Optional[str]) -> None:
        msg = update.effective_message
        if result.reply:
            await self.send(msg.chat_id, result.reply, result.site_id, command, reply_to=msg.message_id)
        for out in result.notify:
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
        if update.effective_chat.type != ChatType.PRIVATE:
            me = context.bot.username or ""
            mentioned = f"@{me}".lower() in msg.text.lower()
            replied = bool(msg.reply_to_message and msg.reply_to_message.from_user
                           and msg.reply_to_message.from_user.id == context.bot.id)
            if not (mentioned or replied):
                return  # logged by log_inbound, not answered
        sender = self._sender(update)
        question = re.sub(rf"@{re.escape(context.bot.username or '')}", "", msg.text, flags=re.I).strip()
        try:
            _, site = await asyncio.to_thread(self.logic.site_for_question, sender, question)
        except BotError as exc:
            await self.send(msg.chat_id, f"⚠️ {exc}", None, None, reply_to=msg.message_id)
            return
        await context.bot.send_chat_action(msg.chat_id, "typing")
        text = await qa.answer(self.summaries, site["id"], question)
        await self.send(msg.chat_id, f"🤖 <b>{fmt.e(site['name'])}</b>\n{fmt.e(text)}\n"
                                     f"<i>Answered from stored measurements only.</i>",
                        site["id"], "ask", reply_to=msg.message_id)

    async def on_added_to_group(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        change = update.my_chat_member
        if change is None or change.new_chat_member.status not in ("member", "administrator"):
            return
        if change.old_chat_member.status in ("member", "administrator"):
            return  # e.g. promoted to admin: not a new arrival
        chat = change.chat
        if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            return
        await self.send(chat.id, "👋 Hello. I keep the shared record for this site: weekly progress, confidence, "
                                 "payments and reports. <b>Every message in this group is logged to the audit trail.</b>\n"
                                 "Lead RTO: run <code>/linkgroup &lt;site&gt;</code> here to connect it to a site.",
                        None, "joined")

    async def on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("Bot handler failed", exc_info=context.error)
        if isinstance(update, Update) and update.effective_chat:
            try:
                await self.send(update.effective_chat.id,
                                "⚠️ Something went wrong handling that. It has been logged; please try again.",
                                None, "error")
            except Exception:
                log.exception("Could not report the error to the chat")
