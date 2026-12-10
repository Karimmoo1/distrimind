"""Consistent success response envelope shared by both frontends."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from fastapi import Request
from pydantic import BaseModel, Field

T = TypeVar("T")


class Meta(BaseModel):
    request_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ApiResponse(BaseModel, Generic[T]):
    data: T
    meta: Meta


class PaginatedData(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int


def success(request: Request, data: Any) -> dict[str, Any]:
    """Serialize to a plain dict so FastAPI response validation stays predictable."""
    return ApiResponse(data=data, meta=Meta(request_id=request.state.request_id)).model_dump(
        mode="json"
    )


def paginated(
    request: Request,
    items: list[Any],
    *,
    total: int,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    pages = (total + page_size - 1) // page_size if page_size else 0
    return success(
        request,
        PaginatedData(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            pages=pages,
        ).model_dump(mode="json"),
    )
