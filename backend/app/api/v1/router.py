from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.controllers import (
    chat_controller,
    conversation_controller,
    health_controller,
    model_controller,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health_controller.router)
api_v1_router.include_router(model_controller.router)
api_v1_router.include_router(conversation_controller.router)
api_v1_router.include_router(chat_controller.router)
