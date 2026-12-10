"""Normalized business tables (identity-linked subset; extended in Milestone 2)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.business.enums import DeliveryStatus, EntityStatus, OrderStatus
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class Retailer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "retailers"
    __table_args__ = (Index("ix_retailers_status_city", "status", "city"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(120))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    status: Mapped[EntityStatus] = mapped_column(
        Enum(EntityStatus, name="entity_status"), default=EntityStatus.ACTIVE, nullable=False
    )

    assignments: Mapped[list["RetailerAssignment"]] = relationship(
        back_populates="retailer", cascade="all, delete-orphan", lazy="raise"
    )


class SalesRepresentative(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sales_representatives"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    manager_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    territory: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    assignments: Mapped[list["RetailerAssignment"]] = relationship(
        back_populates="sales_representative", cascade="all, delete-orphan", lazy="raise"
    )


class RetailerAssignment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "retailer_assignments"
    __table_args__ = (
        Index("ix_retailer_assignments_rep", "sales_representative_id", "is_active"),
    )

    retailer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("retailers.id", ondelete="CASCADE"), nullable=False
    )
    sales_representative_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("sales_representatives.id", ondelete="CASCADE"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    retailer: Mapped[Retailer] = relationship(back_populates="assignments", lazy="raise")
    sales_representative: Mapped[SalesRepresentative] = relationship(
        back_populates="assignments", lazy="raise"
    )


class ProductCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "product_categories"

    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)

    products: Mapped[list["Product"]] = relationship(back_populates="category", lazy="raise")


class Product(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (Index("ix_products_category_active", "category_id", "is_active"),)

    sku: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("product_categories.id", ondelete="RESTRICT"), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="piece")
    base_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    category: Mapped[ProductCategory] = relationship(back_populates="products", lazy="raise")
    inventory: Mapped[list["Inventory"]] = relationship(back_populates="product", lazy="raise")


class Warehouse(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "warehouses"

    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    city: Mapped[str | None] = mapped_column(String(120))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    capacity_units: Mapped[int] = mapped_column(Integer, default=10_000, nullable=False)

    inventory: Mapped[list["Inventory"]] = relationship(back_populates="warehouse", lazy="raise")


class Inventory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory"
    __table_args__ = (
        Index("ix_inventory_product_warehouse", "product_id", "warehouse_id", unique=True),
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("warehouses.id", ondelete="CASCADE"), nullable=False
    )
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product: Mapped[Product] = relationship(back_populates="inventory", lazy="raise")
    warehouse: Mapped[Warehouse] = relationship(back_populates="inventory", lazy="raise")

    @property
    def available_quantity(self) -> int:
        return self.quantity_on_hand - self.reserved_quantity


class Order(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_retailer_status", "retailer_id", "status"),)

    retailer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("retailers.id", ondelete="CASCADE"), nullable=False
    )
    sales_representative_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("sales_representatives.id", ondelete="SET NULL")
    )
    status: Mapped[OrderStatus] = mapped_column(
        Enum(OrderStatus, name="order_status"), default=OrderStatus.PENDING, nullable=False
    )
    ordered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, index=True
    )
    required_by: Mapped[date | None] = mapped_column(Date)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", lazy="raise")
    deliveries: Mapped[list["Delivery"]] = relationship(back_populates="order", lazy="raise")


class OrderItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "order_items"

    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    order: Mapped[Order] = relationship(back_populates="items", lazy="raise")


class SalesTransaction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sales_transactions"
    __table_args__ = (
        Index("ix_sales_product_date", "product_id", "sold_on"),
        Index("ix_sales_retailer_date", "retailer_id", "sold_on"),
    )

    retailer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("retailers.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    sold_on: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str] = mapped_column(String(40), default="RETAIL", nullable=False)


class Vehicle(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vehicles"

    plate_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    driver_name: Mapped[str] = mapped_column(String(150), nullable=False)
    capacity_units: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    deliveries: Mapped[list["Delivery"]] = relationship(back_populates="vehicle", lazy="raise")


class Delivery(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "deliveries"
    __table_args__ = (Index("ix_deliveries_date_status", "planned_date", "status"),)

    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    retailer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("retailers.id", ondelete="CASCADE"), nullable=False
    )
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("vehicles.id", ondelete="SET NULL")
    )
    planned_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[DeliveryStatus] = mapped_column(
        Enum(DeliveryStatus, name="delivery_status"),
        default=DeliveryStatus.PLANNED,
        nullable=False,
    )
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    sequence: Mapped[int | None] = mapped_column(Integer)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))

    order: Mapped[Order] = relationship(back_populates="deliveries", lazy="raise")
    vehicle: Mapped[Vehicle | None] = relationship(back_populates="deliveries", lazy="raise")


class PricingHistory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "pricing_history"
    __table_args__ = (Index("ix_pricing_history_product_date", "product_id", "effective_from"),)

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    old_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    new_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    changed_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(Text)


class AppConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    value: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text)
