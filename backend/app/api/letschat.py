"""Test chat (/letschat page): try every configured AI provider and key. Nothing is stored."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_admin
from app.services.llm import letschat

router = APIRouter(prefix="/api/letschat", tags=["letschat"], dependencies=[Depends(require_admin)])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=30_000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=60)
    provider: Literal["auto", "gemini_web", "gemini", "groq", "cloudflare"] = "auto"
    key_index: int | None = Field(default=None, ge=0)
    model: str | None = Field(default=None, max_length=120)
    system: str | None = Field(default=None, max_length=4000)
    temperature: float = Field(default=0.5, ge=0, le=2)


@router.get("/options")
def chat_options():
    return letschat.options()


@router.get("/models")
def chat_models(provider: Literal["gemini_web", "gemini", "groq", "cloudflare"], refresh: bool = False):
    """Live model list from the provider. On failure: the built-in suggestions plus the error."""
    return letschat.list_models(provider, refresh)


@router.post("")
def chat(body: ChatIn):
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be yours.")
    try:
        return letschat.chat(
            [m.model_dump() for m in body.messages],
            provider=body.provider,
            key_index=body.key_index,
            model=body.model,
            system=body.system,
            temperature=body.temperature,
        )
    except letschat.ChatFailed as e:
        raise HTTPException(502, {"message": str(e), "attempts": e.attempts}) from e
