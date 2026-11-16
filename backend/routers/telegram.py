"""
Telegram webhook: POST /telegram/webhook/{secret}

Two checks, both required: the secret in the path and Telegram's X-Telegram-Bot-Api-Secret-Token
header must both equal TELEGRAM_WEBHOOK_SECRET (setWebhook is called with secret_token set to it).
Anything else gets 404, so the endpoint does not reveal itself. A verified update is handed to the
bot application in app.state.telegram_app (started in Phase 3); until then the answer is 503.
"""
import hmac
import logging

from fastapi import APIRouter, Header, HTTPException, Request

from backend.config import settings

log = logging.getLogger(__name__)
router = APIRouter()


def _matches(given: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


@router.post("/telegram/webhook/{secret}", include_in_schema=False)
async def telegram_webhook(secret: str, request: Request,
                           x_telegram_bot_api_secret_token: str = Header(default="")):
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    if not (_matches(secret, expected) and _matches(x_telegram_bot_api_secret_token, expected)):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        update = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Body is not JSON")

    bot = getattr(request.app.state, "telegram_app", None)
    if bot is None:
        raise HTTPException(status_code=503, detail="Telegram bot is not running on this server")
    await bot.process_json(update)
    return {"ok": True}
