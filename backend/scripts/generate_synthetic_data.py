"""Deterministic synthetic dataset generator for development and demos.

The generator never calls external services. Every random decision derives from a
single seed so two runs with the same options produce the same business dataset.
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.enums import DeliveryStatus, EntityStatus, OrderStatus
from app.business.models import (
    AppConfig,
    Delivery,
    Inventory,
    Order,
    OrderItem,
    PricingHistory,
    Product,
    ProductCategory,
    Retailer,
    RetailerAssignment,
    SalesRepresentative,
    SalesTransaction,
    Vehicle,
    Warehouse,
)
from app.core.config import Settings
from app.core.errors import ConflictError
from app.core.logging import logger

CATEGORY_NAMES: tuple[str, ...] = (
    "Beverages",
    "Snacks",
    "Dairy & Eggs",
    "Bakery",
    "Household",
    "Personal Care",
    "Frozen Foods",
    "Canned Goods",
)

PRODUCT_NAMES: dict[str, tuple[str, ...]] = {
    "Beverages": ("Sparkling Water", "Orange Juice", "Green Tea", "Coffee Beans", "Apple Juice"),
    "Snacks": ("Potato Chips", "Roasted Nuts", "Chocolate Bar", "Granola Bar", "Popcorn"),
    "Dairy & Eggs": ("Whole Milk", "Greek Yogurt", "Cheddar Cheese", "Free Range Eggs", "Butter"),
    "Bakery": ("Sourdough Bread", "Croissant", "Bagels", "Muffins", "Flatbread"),
    "Household": ("Dish Soap", "Laundry Detergent", "Paper Towels", "Trash Bags", "All Purpose Cleaner"),
    "Personal Care": ("Shampoo", "Toothpaste", "Body Lotion", "Hand Soap", "Razor Blades"),
    "Frozen Foods": ("Frozen Peas", "Frozen Pizza", "Ice Cream", "Frozen Berries", "French Fries"),
    "Canned Goods": ("Canned Tomatoes", "Canned Beans", "Tuna", "Chicken Soup", "Olive Oil"),
}

CITY_COORDINATES: tuple[tuple[str, float, float], ...] = (
    ("Cairo", 30.0444, 31.2357),
    ("Alexandria", 31.2001, 29.9187),
    ("Giza", 30.0131, 31.2089),
    ("Luxor", 25.6872, 32.6396),
    ("Aswan", 24.0889, 32.8998),
    ("Port Said", 31.2653, 32.3019),
    ("Suez", 29.9668, 32.5498),
    ("Mansoura", 31.0364, 31.3807),
    ("Tanta", 30.7833, 31.0167),
    ("Assiut", 27.1808, 31.1837),
    ("Minya", 28.0871, 30.7618),
    ("Ismailia", 30.5965, 32.2715),
)

MONTHLY_SEASONALITY: dict[int, float] = {
    1: 1.25, 2: 1.10, 3: 0.95, 4: 0.90, 5: 1.00, 6: 0.85,
    7: 0.80, 8: 0.90, 9: 1.05, 10: 1.15, 11: 1.30, 12: 1.45,
}
WEEKDAY_SEASONALITY: tuple[float, ...] = (0.85, 0.90, 0.95, 1.00, 1.10, 1.35, 1.20)


def money(value: float) -> Decimal:
    """Round to currency precision without binary-float artefacts."""
    return Decimal(str(round(value, 2)))


@dataclass(frozen=True)
class GenerationOptions:
    """All knobs of the synthetic dataset; kept explicit for reproducible tests."""

    seed: int = 20240101
    anchor_date: date = date(2024, 1, 1)
    history_days: int = 365
    products_per_category: int = 5
    retailer_count: int = 12
    representative_count: int = 4
    warehouse_count: int = 3
    vehicle_count: int = 5
    order_history_days: int = 120
    orders_per_retailer: int = 8
    products_per_retailer: int = 12

    @classmethod
    def from_settings(cls, settings: Settings) -> "GenerationOptions":
        return cls(
            seed=settings.synthetic_seed,
            anchor_date=date.fromisoformat(settings.synthetic_anchor_date),
        )

    def __post_init__(self) -> None:
        if self.history_days < 30:
            raise ValueError("history_days must be at least 30")
        if not 1 <= self.retailer_count <= len(CITY_COORDINATES):
            raise ValueError(f"retailer_count must be between 1 and {len(CITY_COORDINATES)}")
        if self.representative_count < 1 or self.warehouse_count < 1 or self.vehicle_count < 1:
            raise ValueError("representative_count, warehouse_count and vehicle_count must be positive")
        if self.products_per_retailer < 2:
            raise ValueError("products_per_retailer must be at least 2")


@dataclass
class DatasetSummary:
    """Counts returned to operators and tests after a successful generation."""

    seed: int
    anchor_date: date
    counts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "seed": self.seed,
            "anchor_date": self.anchor_date.isoformat(),
            "counts": dict(sorted(self.counts.items())),
        }


class SyntheticDataGenerator:
    """Builds a complete, internally consistent business dataset."""

    def __init__(
        self,
        session: AsyncSession,
        options: GenerationOptions | None = None,
    ) -> None:
        self.session = session
        self.options = options or GenerationOptions()
        self.random = random.Random(self.options.seed)

    async def generate(
        self,
        *,
        retailer_user_ids: list[uuid.UUID],
        representative_user_ids: list[uuid.UUID],
        manager_user_id: uuid.UUID,
    ) -> DatasetSummary:
        """Generate all business rows linked to previously created identity rows."""
        if len(retailer_user_ids) < self.options.retailer_count:
            raise ValueError("Not enough retailer user IDs for the requested dataset size")
        if len(representative_user_ids) < self.options.representative_count:
            raise ValueError("Not enough representative user IDs for the requested dataset size")
        if await self._has_business_data():
            raise ConflictError("Synthetic business data already exists; reset the database first")

        summary = DatasetSummary(seed=self.options.seed, anchor_date=self.options.anchor_date)
        categories = await self._create_categories(summary)
        products = await self._create_products(categories, summary)
        retailers = await self._create_retailers(retailer_user_ids, summary)
        representatives = await self._create_representatives(
            representative_user_ids, manager_user_id, summary
        )
        await self._create_assignments(retailers, representatives, summary)
        warehouses = await self._create_warehouses(summary)
        vehicles = await self._create_vehicles(summary)
        await self._create_inventory(products, warehouses, summary)
        retailer_products = await self._create_sales(retailers, products, summary)
        await self._create_orders(retailers, retailer_products, vehicles, summary)
        await self._create_pricing_history(products, manager_user_id, summary)
        await self._create_app_config(summary)

        logger.info(
            "synthetic dataset generated",
            extra={"seed": self.options.seed, "counts": summary.counts},
        )
        return summary

    async def _has_business_data(self) -> bool:
        count = await self.session.scalar(select(func.count()).select_from(Product))
        return bool(count)

    async def _add(self, rows: list[object], key: str | None = None, summary: DatasetSummary | None = None) -> None:
        self.session.add_all(rows)
        await self.session.flush()
        if key and summary is not None:
            summary.counts[key] = len(rows)

    async def _create_categories(self, summary: DatasetSummary) -> list[ProductCategory]:
        categories = [
            ProductCategory(name=name, description=f"Synthetic {name.lower()} catalogue")
            for name in CATEGORY_NAMES
        ]
        await self._add(categories, "product_categories", summary)
        return categories

    async def _create_products(
        self, categories: list[ProductCategory], summary: DatasetSummary
    ) -> list[Product]:
        products: list[Product] = []
        for category in categories:
            names = PRODUCT_NAMES[category.name]
            for index, name in enumerate(names[: self.options.products_per_category]):
                cost = money(self.random.uniform(1.5, 18.0))
                margin = self.random.uniform(1.25, 1.85)
                products.append(
                    Product(
                        sku=f"{category.name[:3].upper()}-{index + 1:03d}",
                        name=f"{name} {index + 1}",
                        category_id=category.id,
                        unit=self.random.choice(("piece", "pack", "bottle", "kg")),
                        base_price=money(float(cost) * margin),
                        cost=cost,
                        description=f"Synthetic {name.lower()} for {category.name.lower()} demand testing.",
                        is_active=True,
                    )
                )
        await self._add(products, "products", summary)
        return products

    async def _create_retailers(
        self, user_ids: list[uuid.UUID], summary: DatasetSummary
    ) -> list[Retailer]:
        retailers: list[Retailer] = []
        for index in range(self.options.retailer_count):
            city, latitude, longitude = CITY_COORDINATES[index]
            retailers.append(
                Retailer(
                    user_id=user_ids[index],
                    business_name=f"Demo Retailer {index + 1:02d}",
                    contact_email=f"retailer{index + 1:02d}@example.invalid",
                    phone=f"+20 100 {index + 1:06d}",
                    address=f"{index + 10} Demo Street, {city}",
                    city=city,
                    latitude=Decimal(str(latitude)),
                    longitude=Decimal(str(longitude)),
                    status=EntityStatus.ACTIVE if index % 7 else EntityStatus.INACTIVE,
                )
            )
        await self._add(retailers, "retailers", summary)
        return retailers

    async def _create_representatives(
        self,
        user_ids: list[uuid.UUID],
        manager_user_id: uuid.UUID,
        summary: DatasetSummary,
    ) -> list[SalesRepresentative]:
        representatives = [
            SalesRepresentative(
                user_id=user_id,
                manager_id=manager_user_id,
                territory=", ".join(
                    city for city, _, _ in CITY_COORDINATES[index * 3 : index * 3 + 3]
                ),
                is_active=True,
            )
            for index, user_id in enumerate(user_ids[: self.options.representative_count])
        ]
        await self._add(representatives, "sales_representatives", summary)
        return representatives

    async def _create_assignments(
        self,
        retailers: list[Retailer],
        representatives: list[SalesRepresentative],
        summary: DatasetSummary,
    ) -> None:
        rows = [
            RetailerAssignment(
                retailer_id=retailer.id,
                sales_representative_id=representatives[index % len(representatives)].id,
                is_active=True,
            )
            for index, retailer in enumerate(retailers)
            if retailer.status == EntityStatus.ACTIVE
        ]
        await self._add(rows, "retailer_assignments", summary)

    async def _create_warehouses(self, summary: DatasetSummary) -> list[Warehouse]:
        warehouses = [
            Warehouse(
                name=f"Demo Warehouse {index + 1:02d}",
                city=city,
                latitude=Decimal(str(latitude)),
                longitude=Decimal(str(longitude)),
                capacity_units=10_000 + index * 2_500,
            )
            for index, (city, latitude, longitude) in enumerate(
                CITY_COORDINATES[: self.options.warehouse_count]
            )
        ]
        await self._add(warehouses, "warehouses", summary)
        return warehouses

    async def _create_vehicles(self, summary: DatasetSummary) -> list[Vehicle]:
        vehicles = [
            Vehicle(
                plate_number=f"DEMO-{index + 1:03d}",
                driver_name=f"Demo Driver {index + 1:02d}",
                capacity_units=500 + index * 150,
                is_active=True,
            )
            for index in range(self.options.vehicle_count)
        ]
        await self._add(vehicles, "vehicles", summary)
        return vehicles

    async def _create_inventory(
        self,
        products: list[Product],
        warehouses: list[Warehouse],
        summary: DatasetSummary,
    ) -> None:
        rows: list[Inventory] = []
        for index, product in enumerate(products):
            for warehouse_index, warehouse in enumerate(warehouses):
                low_stock = (index + warehouse_index) % 11 == 0
                quantity = self.random.randint(4, 18) if low_stock else self.random.randint(60, 520)
                rows.append(
                    Inventory(
                        product_id=product.id,
                        warehouse_id=warehouse.id,
                        quantity_on_hand=quantity,
                        reserved_quantity=min(quantity, self.random.randint(0, 12)),
                    )
                )
        await self._add(rows, "inventory", summary)

    async def _create_sales(
        self,
        retailers: list[Retailer],
        products: list[Product],
        summary: DatasetSummary,
    ) -> dict[uuid.UUID, list[Product]]:
        """Create a year of daily sales with weekday and monthly seasonality."""
        retailer_products: dict[uuid.UUID, list[Product]] = {}
        rows: list[SalesTransaction] = []
        for retailer_index, retailer in enumerate(retailers):
            chosen = self.random.sample(products, min(self.options.products_per_retailer, len(products)))
            retailer_products[retailer.id] = chosen
            retailer_factor = 0.7 + retailer_index * 0.06
            product_factors = {product.id: self.random.uniform(0.6, 1.7) for product in chosen}
            for day_offset in range(self.options.history_days):
                sold_on = self.options.anchor_date - timedelta(days=day_offset)
                weekday = WEEKDAY_SEASONALITY[sold_on.weekday()]
                monthly = MONTHLY_SEASONALITY[sold_on.month]
                for product in chosen:
                    noise = self.random.uniform(0.75, 1.30)
                    expected = 3.0 * monthly * weekday * retailer_factor * product_factors[product.id] * noise
                    quantity = max(1, int(round(expected)))
                    rows.append(
                        SalesTransaction(
                            retailer_id=retailer.id,
                            product_id=product.id,
                            quantity=quantity,
                            amount=money(quantity * float(product.base_price)),
                            sold_on=sold_on,
                            channel=self.random.choice(("RETAIL", "ONLINE", "WHOLESALE")),
                        )
                    )
            if len(rows) >= 2_000:
                await self._add(rows)
                rows = []
        if rows:
            await self._add(rows)
        summary.counts["sales_transactions"] = (
            self.options.history_days
            * min(self.options.products_per_retailer, len(products))
            * len(retailers)
        )
        return retailer_products

    async def _create_orders(
        self,
        retailers: list[Retailer],
        retailer_products: dict[uuid.UUID, list[Product]],
        vehicles: list[Vehicle],
        summary: DatasetSummary,
    ) -> None:
        orders: list[Order] = []
        items: list[OrderItem] = []
        deliveries: list[Delivery] = []
        ordered_on = self.options.anchor_date - timedelta(days=self.options.order_history_days)
        for index, retailer in enumerate(retailers):
            for order_number in range(self.options.orders_per_retailer):
                day = ordered_on + timedelta(days=(order_number * 13 + index * 5) % self.options.order_history_days)
                roll = self.random.random()
                status = (
                    OrderStatus.DELIVERED if roll < 0.5
                    else OrderStatus.SHIPPED if roll < 0.7
                    else OrderStatus.CONFIRMED if roll < 0.85
                    else OrderStatus.PENDING
                )
                order = Order(
                    retailer_id=retailer.id,
                    status=status,
                    ordered_at=datetime.combine(day, time(hour=9 + index % 8), tzinfo=timezone.utc),
                    required_by=day + timedelta(days=3),
                    idempotency_key=f"synthetic-order-{index + 1}-{order_number + 1}",
                )
                orders.append(order)
            await self._add(orders)
            orders = []

            all_orders = await self.session.scalars(
                select(Order).where(Order.retailer_id == retailer.id)
            )
            for order in all_orders:
                chosen = self.random.sample(
                    retailer_products[retailer.id],
                    min(self.options.products_per_retailer, len(retailer_products[retailer.id])),
                )[: self.random.randint(2, 5)]
                total = Decimal("0")
                for product in chosen:
                    quantity = self.random.randint(2, 20)
                    line_total = money(quantity * float(product.base_price))
                    total += line_total
                    items.append(
                        OrderItem(
                            order_id=order.id,
                            product_id=product.id,
                            quantity=quantity,
                            unit_price=product.base_price,
                            line_total=line_total,
                        )
                    )
                order.total_amount = total
                if order.status in (OrderStatus.SHIPPED, OrderStatus.DELIVERED):
                    planned_date = order.ordered_at.date() + timedelta(days=1 + self.random.randint(0, 2))
                    deliveries.append(
                        Delivery(
                            order_id=order.id,
                            retailer_id=retailer.id,
                            vehicle_id=self.random.choice(vehicles).id,
                            planned_date=planned_date,
                            status=(
                                DeliveryStatus.DELIVERED
                                if order.status == OrderStatus.DELIVERED
                                else DeliveryStatus.IN_TRANSIT
                            ),
                            distance_km=money(self._distance_km(retailer)),
                            sequence=self.random.randint(1, 20),
                            latitude=retailer.latitude,
                            longitude=retailer.longitude,
                        )
                    )
        await self._add(items)
        await self._add(deliveries)
        summary.counts["orders"] = self.options.orders_per_retailer * len(retailers)
        summary.counts["order_items"] = len(items)
        summary.counts["deliveries"] = len(deliveries)

    def _distance_km(self, retailer: Retailer) -> float:
        if retailer.latitude is None or retailer.longitude is None:
            return self.random.uniform(10, 250)
        return abs(math.sin(float(retailer.latitude))) * 9_000 + self.random.uniform(1, 60)

    async def _create_pricing_history(
        self, products: list[Product], manager_user_id: uuid.UUID, summary: DatasetSummary
    ) -> None:
        rows = [
            PricingHistory(
                product_id=product.id,
                old_price=money(float(product.base_price) * 0.9),
                new_price=product.base_price,
                effective_from=datetime.combine(
                    self.options.anchor_date - timedelta(days=90),
                    time(hour=8, tzinfo=timezone.utc),
                ),
                changed_by=manager_user_id,
                approved_by=manager_user_id,
                reason="Synthetic seasonal repricing",
            )
            for index, product in enumerate(products)
            if index % 3 == 0
        ]
        await self._add(rows, "pricing_history", summary)

    async def _create_app_config(self, summary: DatasetSummary) -> None:
        rows = [
            AppConfig(
                key="synthetic_dataset",
                value=summary.as_dict(),
                description="Metadata of the currently generated demo dataset",
            ),
            AppConfig(
                key="demo_notice",
                value={"message": "Development dataset only; never use these credentials in production."},
                description="Operator notice shown by development tooling",
            ),
        ]
        await self._add(rows, "app_config", summary)
