"""Scoped read-only business APIs shared by both frontends and agent tools."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentPrincipal
from app.business import schemas
from app.business.enums import DeliveryStatus, OrderStatus
from app.business.service import BusinessService
from app.core.responses import success
from app.db.session import get_session

router = APIRouter(prefix="/business", tags=["business"])


def _service(session: AsyncSession = Depends(get_session)) -> BusinessService:
    return BusinessService(session)


@router.get("/categories", summary="List product categories")
async def list_categories(
    request: Request,
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.categories()
    return success(request, [schemas.CategoryResult.model_validate(row).model_dump(mode="json") for row in rows])


@router.get("/products", summary="Browse available products")
async def list_products(
    request: Request,
    category_id: uuid.UUID | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.products(category_id=category_id, limit=page_size, offset=(page - 1) * page_size)
    return success(request, [schemas.ProductResult.model_validate(row).model_dump(mode="json") for row in rows])


@router.get("/products/{product_id}", summary="Retrieve a product")
async def get_product(
    request: Request,
    product_id: uuid.UUID,
    service: BusinessService = Depends(_service),
) -> dict:
    row = await service.product(product_id)
    return success(request, schemas.ProductResult.model_validate(row).model_dump(mode="json"))


@router.get("/products/{product_id}/pricing-history", summary="Pricing history (Manager / Sales Rep)")
async def pricing_history(
    request: Request,
    product_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.pricing_history(principal, product_id)
    return success(
        request,
        [schemas.PricingHistoryResult.model_validate(row).model_dump(mode="json") for row in rows],
    )


@router.get("/retailers", summary="List retailers visible to the current user")
async def list_retailers(
    request: Request,
    principal: CurrentPrincipal,
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.retailers(principal)
    return success(request, [schemas.RetailerResult.model_validate(row).model_dump(mode="json") for row in rows])


@router.get("/orders", summary="List orders within the current scope")
async def list_orders(
    request: Request,
    principal: CurrentPrincipal,
    retailer_id: uuid.UUID | None = Query(None),
    status: OrderStatus | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.orders(principal, retailer_id=retailer_id, status=status, limit=limit)
    return success(request, [schemas.OrderResult.model_validate(row).model_dump(mode="json") for row in rows])


@router.get("/sales", summary="List purchase history within the current scope")
async def list_sales(
    request: Request,
    principal: CurrentPrincipal,
    retailer_id: uuid.UUID | None = Query(None),
    product_id: uuid.UUID | None = Query(None),
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    limit: int = Query(1_000, ge=1, le=5_000),
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.sales(
        principal,
        retailer_id=retailer_id,
        product_id=product_id,
        from_date=from_date,
        to_date=to_date,
        limit=limit,
    )
    return success(
        request,
        [schemas.SalesTransactionResult.model_validate(row).model_dump(mode="json") for row in rows],
    )


@router.get("/inventory", summary="Inventory levels (Manager / Sales Rep)")
async def list_inventory(
    request: Request,
    principal: CurrentPrincipal,
    product_id: uuid.UUID | None = Query(None),
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.inventory(principal, product_id=product_id)
    return success(request, [schemas.InventoryResult.model_validate(row).model_dump(mode="json") for row in rows])


@router.get("/warehouses", summary="Warehouses (Manager / Sales Rep)")
async def list_warehouses(
    request: Request,
    principal: CurrentPrincipal,
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.warehouses(principal)
    return success(request, [{"id": str(row.id), "name": row.name, "city": row.city, "capacity_units": row.capacity_units} for row in rows])


@router.get("/vehicles", summary="Vehicles (Manager / Sales Rep)")
async def list_vehicles(
    request: Request,
    principal: CurrentPrincipal,
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.vehicles(principal)
    return success(request, [{"id": str(row.id), "plate_number": row.plate_number, "capacity_units": row.capacity_units} for row in rows])


@router.get("/deliveries", summary="Delivery schedule within the current scope")
async def list_deliveries(
    request: Request,
    principal: CurrentPrincipal,
    planned_from: date | None = Query(None),
    planned_to: date | None = Query(None),
    status: DeliveryStatus | None = Query(None),
    limit: int = Query(200, ge=1, le=1_000),
    service: BusinessService = Depends(_service),
) -> dict:
    rows = await service.deliveries(
        principal, planned_from=planned_from, planned_to=planned_to, status=status, limit=limit
    )
    return success(request, [schemas.DeliveryResult.model_validate(row).model_dump(mode="json") for row in rows])
