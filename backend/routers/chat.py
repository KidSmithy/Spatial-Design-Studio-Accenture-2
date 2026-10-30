import logging

from fastapi import APIRouter, HTTPException
from google.genai import errors as genai_errors

from backend.agents.adk_arbiter import AdkRunError
from backend.agents.adk_assistant import assistants
from backend.models.schemas import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/chat", response_model=ChatResponse, summary="Ask the site assistant a question")
async def chat(request: ChatRequest):
    """
    One conversational turn. The assistant answers from the stored timeline through tools and may
    attach footage (still frames or clips) for the user to view. Conversations are kept in memory per
    session_id and are lost when the backend restarts. 503 if the model call fails.
    """
    try:
        reply, attachments = await assistants.chat(request.session_id, request.message.strip())
    except (AdkRunError, genai_errors.APIError) as exc:
        logger.exception("Chat failed")
        raise HTTPException(status_code=503, detail=f"The assistant could not answer: {exc}")
    return ChatResponse(reply=reply, attachments=attachments)
