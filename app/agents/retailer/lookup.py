"""Read-only business data lookup interfaces.

No PostgreSQL schema or connection is assumed here. A future adapter should
implement ``BusinessDataRepository`` and perform only SELECT operations.
"""

from __future__ import annotations

from typing import Protocol


class LookupUnavailableError(RuntimeError):
    """Raised when no data adapter is available."""


class LookupEmptyResult(dict):
    """Represents a successfully completed lookup with no matching rows."""


class BusinessDataRepository(Protocol):
    """Future database repository contract. Implementations must be read-only."""

    def get_product(self, product_id: str) -> dict | None: ...

    def get_product_price(self, product_id: str) -> dict | None: ...

    def get_promotions(self, product_id: str | None = None) -> list[dict]: ...

    def get_retailer_orders(self, retailer_id: str) -> list[dict]: ...

    def get_order_status(self, order_id: str) -> dict | None: ...


class SyntheticLookupRepository:
    """Synthetic, explicitly test-only repository. It is never a production source."""

    source = "synthetic"


def product_lookup(repository: BusinessDataRepository, product_id: str) -> dict:
    if not product_id:
        raise ValueError("product_id is required")
    try:
        result = repository.get_product(product_id)
    except NotImplementedError as exc:
        raise LookupUnavailableError("Product lookup is not implemented by the configured adapter") from exc
    if result is None:
        return {"status": "empty", "source": "database", "data": None}
    return {"status": "found", "source": "database", "data": result}


def price_lookup(repository: BusinessDataRepository, product_id: str) -> dict:
    if not product_id:
        raise ValueError("product_id is required")
    try:
        result = repository.get_product_price(product_id)
    except NotImplementedError as exc:
        raise LookupUnavailableError("Price lookup is not implemented by the configured adapter") from exc
    if result is None:
        return {"status": "empty", "source": "database", "data": None}
    return {"status": "found", "source": "database", "data": result}


def promotion_lookup(repository: BusinessDataRepository, product_id: str | None = None) -> dict:
    try:
        result = repository.get_promotions(product_id)
    except NotImplementedError as exc:
        raise LookupUnavailableError("Promotion lookup is not implemented by the configured adapter") from exc
    if not result:
        return {"status": "empty", "source": "database", "data": []}
    return {"status": "found", "source": "database", "data": result}


def order_lookup(repository: BusinessDataRepository, retailer_id: str) -> dict:
    if not retailer_id:
        raise LookupUnavailableError("retailer_id is required for an order lookup")
    try:
        result = repository.get_retailer_orders(retailer_id)
    except NotImplementedError as exc:
        raise LookupUnavailableError("Order lookup is not implemented by the configured adapter") from exc
    if not result:
        return {"status": "empty", "source": "database", "data": []}
    return {"status": "found", "source": "database", "data": result}


def order_status_lookup(repository: BusinessDataRepository, order_id: str) -> dict:
    if not order_id:
        raise ValueError("order_id is required")
    try:
        result = repository.get_order_status(order_id)
    except NotImplementedError as exc:
        raise LookupUnavailableError("Order status lookup is not implemented by the configured adapter") from exc
    if result is None:
        return {"status": "empty", "source": "database", "data": None}
    return {"status": "found", "source": "database", "data": result}
