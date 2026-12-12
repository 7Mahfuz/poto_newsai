"""Test chat (/letschat page): try every configured AI provider and key, or make a picture with Cloudflare
Workers AI (the only service used for pictures). Nothing is stored."""

import base64
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_admin
from app.services import image_edit
from app.services.llm import letschat

router = APIRouter(prefix="/api/letschat", tags=["letschat"], dependencies=[Depends(require_admin)])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=30_000)


class ChatIn(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=60)
    provider: Literal["auto", "gemini_web", "gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter"] = "auto"
    key_index: int | None = Field(default=None, ge=0)
    model: str | None = Field(default=None, max_length=120)
    system: str | None = Field(default=None, max_length=4000)
    temperature: float = Field(default=0.5, ge=0, le=2)


@router.get("/options")
def chat_options():
    return letschat.options()


@router.get("/models")
def chat_models(provider: Literal["gemini_web", "gemini", "groq", "freemodel", "bynara", "tokenharbor", "openrouter"], refresh: bool = False):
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


class PictureIn(BaseModel):
    description: str = Field(min_length=3, max_length=1500)
    shape: Literal["wide", "square", "portrait"] = "wide"
    text: str | None = Field(default=None, max_length=60)


@router.get("/picture")
def picture_status():
    """Whether pictures can be made, and how many Cloudflare accounts are free to take one right now."""
    accounts = image_edit.pool_status()
    return {
        "available": image_edit.available(),
        "accounts": len(accounts),
        "resting": sum(1 for a in accounts if a.get("cooling_down_s", 0) > 0),
        "model": image_edit.gen_model(),
    }


@router.post("/picture")
def picture(body: PictureIn):
    """A new picture from the description (5-60 seconds), returned inline as a data URL. Nothing is saved."""
    start = time.monotonic()
    try:
        data, ctype = image_edit.fit_shape(*image_edit.generate(body.description, shape=body.shape, text=body.text), body.shape)
    except image_edit.ImageEditError as e:
        raise HTTPException(503 if not image_edit.available() else 502, str(e)) from e
    return {
        "image": f"data:{ctype};base64,{base64.b64encode(data).decode()}",
        "content_type": ctype,
        "bytes": len(data),
        "model": image_edit.gen_model(body.text),
        "shape": body.shape,
        "ms": round((time.monotonic() - start) * 1000),
    }
