"""Versioned API router aggregation."""

from fastapi import APIRouter

from app.agents.router import router as deterministic_agents_router
from app.agents.retailer.router import router as retailer_agent_router
from app.api.v1 import health
from app.approvals.router import router as approvals_router
from app.auth.router import router as auth_router
from app.business.router import router as business_router
from app.chat.router import router as chat_router
from app.memory.router import router as memory_router
from app.users.router import router as users_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(business_router)
api_router.include_router(chat_router)
api_router.include_router(memory_router)
api_router.include_router(approvals_router)
api_router.include_router(retailer_agent_router)
api_router.include_router(deterministic_agents_router)
