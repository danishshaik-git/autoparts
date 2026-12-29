from datetime import datetime
from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    CheckConstraint,
    Column,
    ForeignKey,
    Identity,
    Index,
    text,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    TIMESTAMP,
    func,
)
from sqlalchemy.orm import relationship

from app.database import Base


class Category(Base):
    __tablename__ = "categories"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    name = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    parts = relationship("Part", back_populates="category", cascade="save-update, merge")

    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="categories_name_not_empty_check"),
        Index("idx_categories_name_lower", func.lower(func.btrim(name)), unique=True),
    )


class Supplier(Base):
    __tablename__ = "suppliers"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    name = Column(Text, nullable=False)
    contact_person = Column(Text, nullable=True)
    phone = Column(String(32), nullable=True)
    email = Column(Text, nullable=True)
    gstin = Column(CHAR(15), nullable=True)
    address = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    parts = relationship("Part", back_populates="supplier")

    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="suppliers_name_not_empty_check"),
        CheckConstraint(
            "gstin IS NULL OR gstin ~ '^[0-9A-Z]{15}$'",
            name="suppliers_gstin_format_check",
        ),
        Index("idx_suppliers_gstin_unique", gstin, unique=True),
        Index("idx_suppliers_name_lower", func.lower(name)),
    )


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    make = Column(Text, nullable=False)
    model = Column(Text, nullable=False)
    variant = Column(Text, nullable=True)
    vehicle_type = Column(Text, nullable=False)
    fuel_type = Column(Text, nullable=True)
    year_from = Column(SmallInteger, nullable=True)
    year_to = Column(SmallInteger, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    compatibilities = relationship(
        "PartCompatibility", back_populates="vehicle", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("btrim(make) <> ''", name="vehicles_make_not_empty_check"),
        CheckConstraint("btrim(model) <> ''", name="vehicles_model_not_empty_check"),
        CheckConstraint(
            "vehicle_type IN ('bike', 'scooter', 'moped', 'three_wheeler', 'other')",
            name="vehicles_vehicle_type_check",
        ),
        CheckConstraint(
            "fuel_type IS NULL OR fuel_type IN ('petrol', 'diesel', 'cng', 'electric', 'other')",
            name="vehicles_fuel_type_check",
        ),
        CheckConstraint(
            "year_from IS NULL OR (year_from BETWEEN 1886 AND 2200)",
            name="vehicles_year_from_range_check",
        ),
        CheckConstraint(
            "year_to IS NULL OR (year_to BETWEEN 1886 AND 2200)",
            name="vehicles_year_to_range_check",
        ),
        CheckConstraint(
            "year_from IS NULL OR year_to IS NULL OR year_to >= year_from",
            name="vehicles_year_range_order_check",
        ),
        Index(
            "idx_vehicles_unique_record",
            func.lower(func.btrim(make)),
            func.lower(func.btrim(model)),
            func.coalesce(func.lower(func.btrim(variant)), ""),
            func.lower(func.btrim(vehicle_type)),
            func.coalesce(year_from, 0),
            func.coalesce(year_to, 0),
            unique=True,
        ),
        Index(
            "idx_vehicles_make_model",
            func.lower(func.btrim(make)),
            func.lower(func.btrim(model)),
        ),
        Index("idx_vehicles_vehicle_type", vehicle_type),
    )


class Part(Base):
    __tablename__ = "parts"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    part_name = Column(Text, nullable=False)
    part_number = Column(Text, nullable=True)
    brand = Column(Text, nullable=True)
    part_type = Column(Text, nullable=True)
    compatibility_text = Column(Text, nullable=True)
    source = Column(Text, nullable=False, server_default="manual")
    source_key = Column(Text, nullable=True)
    category_id = Column(
        BigInteger, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False
    )
    supplier_id = Column(
        BigInteger, ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=True
    )
    supplier_part_number = Column(Text, nullable=True)
    quantity = Column(Integer, nullable=False, server_default="0")
    minimum_stock = Column(Integer, nullable=False, server_default="0")
    unit = Column(Text, nullable=False, server_default="piece")
    rack_location = Column(Text, nullable=True)
    purchase_price = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    selling_price = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, server_default="true")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    category = relationship("Category", back_populates="parts")
    supplier = relationship("Supplier", back_populates="parts")
    compatibilities = relationship(
        "PartCompatibility", back_populates="part", cascade="all, delete-orphan"
    )
    stock_movements = relationship(
        "StockMovement", back_populates="part", cascade="save-update, merge"
    )

    __table_args__ = (
        CheckConstraint("btrim(part_name) <> ''", name="parts_part_name_not_empty_check"),
        CheckConstraint(
            "part_number IS NULL OR btrim(part_number) <> ''",
            name="parts_part_number_null_or_not_empty_check",
        ),
        CheckConstraint("btrim(source) <> ''", name="parts_source_not_empty_check"),
        CheckConstraint(
            "source <> 'manual' OR part_number IS NOT NULL",
            name="parts_manual_part_number_required_check",
        ),
        CheckConstraint("quantity >= 0", name="parts_quantity_non_negative_check"),
        CheckConstraint("minimum_stock >= 0", name="parts_minimum_stock_non_negative_check"),
        CheckConstraint(
            "unit IN ('piece', 'pair', 'set', 'kit', 'bottle', 'pack', 'roll')",
            name="parts_unit_check",
        ),
        CheckConstraint(
            "purchase_price >= 0.00", name="parts_purchase_price_non_negative_check"
        ),
        CheckConstraint(
            "selling_price >= 0.00", name="parts_selling_price_non_negative_check"
        ),
        Index(
            "idx_parts_manual_part_number_lower",
            func.lower(func.btrim(part_number)),
            unique=True,
            postgresql_where=text("source = 'manual' AND part_number IS NOT NULL"),
        ),
        Index(
            "idx_parts_source_key_unique",
            source_key,
            unique=True,
            postgresql_where=text("source_key IS NOT NULL"),
        ),
        Index("idx_parts_part_number_nonuniq_lower", func.lower(func.btrim(part_number))),
        Index("idx_parts_brand_lower", func.lower(brand)),
        Index("idx_parts_part_type_lower", func.lower(part_type)),
        Index("idx_parts_source", source),
        Index("idx_parts_category_id", category_id),
        Index("idx_parts_supplier_id", supplier_id),
        Index("idx_parts_part_name_lower", func.lower(part_name)),
    )


class PartCompatibility(Base):
    __tablename__ = "part_compatibility"

    part_id = Column(
        BigInteger, ForeignKey("parts.id", ondelete="CASCADE"), primary_key=True
    )
    vehicle_id = Column(
        BigInteger, ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True
    )
    fitment_notes = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    part = relationship("Part", back_populates="compatibilities")
    vehicle = relationship("Vehicle", back_populates="compatibilities")

    __table_args__ = (Index("idx_part_compatibility_vehicle_id", vehicle_id),)


class StockMovement(Base):
    __tablename__ = "stock_movements"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    part_id = Column(
        BigInteger, ForeignKey("parts.id", ondelete="RESTRICT"), nullable=False
    )
    movement_type = Column(Text, nullable=False)
    quantity_change = Column(Integer, nullable=False)
    reason = Column(Text, nullable=False)
    note = Column(Text, nullable=True)
    bill_id = Column(
        BigInteger, ForeignKey("bills.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    part = relationship("Part", back_populates="stock_movements")
    bill = relationship("Bill", back_populates="stock_movements")

    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('stock_in', 'sale', 'return', 'damage', 'adjustment')",
            name="stock_movements_type_check",
        ),
        CheckConstraint("quantity_change <> 0", name="stock_movements_change_non_zero_check"),
        CheckConstraint(
            "(movement_type IN ('stock_in', 'return') AND quantity_change > 0) OR "
            "(movement_type IN ('sale', 'damage') AND quantity_change < 0) OR "
            "(movement_type = 'adjustment' AND quantity_change <> 0)",
            name="stock_movements_type_sign_check",
        ),
        CheckConstraint("btrim(reason) <> ''", name="stock_movements_reason_not_empty_check"),
        Index("idx_stock_movements_part_created", part_id, created_at.desc()),
        Index("idx_stock_movements_created_desc", created_at.desc()),
        Index("idx_stock_movements_type_created", movement_type, created_at.desc()),
        Index("idx_stock_movements_bill_id", bill_id),
    )


class User(Base):
    __tablename__ = "users"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    username = Column(Text, nullable=False)
    password_hash = Column(Text, nullable=False)
    role = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, server_default="true")
    last_login_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint("btrim(username) <> ''", name="users_username_not_empty_check"),
        CheckConstraint("role IN ('owner', 'staff')", name="users_role_check"),
        Index("idx_users_username_lower", func.lower(func.btrim(username)), unique=True),
    )


class ShopSettings(Base):
    __tablename__ = "shop_settings"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    shop_name = Column(Text, nullable=False, server_default="Galaxy AutoParts")
    address = Column(Text, nullable=True)
    phone = Column(Text, nullable=True)
    footer_note = Column(Text, nullable=True, server_default="Thank you for your business!")
    updated_by_user_id = Column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint("btrim(shop_name) <> ''", name="shop_settings_name_not_empty_check"),
    )


class BillSequence(Base):
    __tablename__ = "bill_sequences"

    year = Column(Integer, primary_key=True)
    last_number = Column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        CheckConstraint("last_number >= 0", name="bill_sequences_non_negative_check"),
    )


class Bill(Base):
    __tablename__ = "bills"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    bill_number = Column(Text, nullable=True)
    status = Column(Text, nullable=False, server_default="draft")
    customer_name = Column(Text, nullable=True)
    customer_phone = Column(Text, nullable=True)
    vehicle_number = Column(Text, nullable=True)
    subtotal = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    item_discount_total = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    overall_discount_type = Column(Text, nullable=False, server_default="amount")
    overall_discount_value = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    overall_discount_amount = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    total_discount = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    round_off_enabled = Column(Boolean, nullable=False, server_default="false")
    round_off_amount = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    grand_total = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    payment_mode = Column(Text, nullable=False, server_default="cash")
    payment_details = Column(Text, nullable=True)
    amount_paid = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    balance_due = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    notes = Column(Text, nullable=True)
    created_by_user_id = Column(
        BigInteger, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    finalized_by_user_id = Column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    finalized_at = Column(TIMESTAMP(timezone=True), nullable=True)
    voided_by_user_id = Column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    voided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    void_reason = Column(Text, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    items = relationship(
        "BillItem",
        back_populates="bill",
        cascade="all, delete-orphan",
        order_by="BillItem.sort_order, BillItem.id",
    )
    stock_movements = relationship("StockMovement", back_populates="bill")
    created_by = relationship("User", foreign_keys=[created_by_user_id])
    finalized_by = relationship("User", foreign_keys=[finalized_by_user_id])
    voided_by = relationship("User", foreign_keys=[voided_by_user_id])

    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'finalized', 'void')",
            name="bills_status_check",
        ),
        CheckConstraint(
            "overall_discount_type IN ('amount', 'percent')",
            name="bills_overall_discount_type_check",
        ),
        CheckConstraint(
            "payment_mode IN ('cash', 'upi', 'card', 'credit', 'mixed')",
            name="bills_payment_mode_check",
        ),
        CheckConstraint("subtotal >= 0.00", name="bills_subtotal_non_negative_check"),
        CheckConstraint("item_discount_total >= 0.00", name="bills_item_disc_non_negative_check"),
        CheckConstraint("overall_discount_value >= 0.00", name="bills_overall_disc_val_non_neg"),
        CheckConstraint("overall_discount_amount >= 0.00", name="bills_overall_disc_amt_non_neg"),
        CheckConstraint("total_discount >= 0.00", name="bills_total_discount_non_negative_check"),
        CheckConstraint("grand_total >= 0.00", name="bills_grand_total_non_negative_check"),
        CheckConstraint("amount_paid >= 0.00", name="bills_amount_paid_non_negative_check"),
        CheckConstraint("balance_due >= 0.00", name="bills_balance_due_non_negative_check"),
        Index(
            "idx_bills_bill_number_unique",
            bill_number,
            unique=True,
            postgresql_where=text("bill_number IS NOT NULL"),
        ),
        Index("idx_bills_status", status),
        Index("idx_bills_created_at_desc", created_at.desc()),
        Index("idx_bills_created_by", created_by_user_id),
        Index("idx_bills_customer_phone", customer_phone),
    )


class BillItem(Base):
    __tablename__ = "bill_items"

    id = Column(BigInteger, Identity(always=False), primary_key=True)
    bill_id = Column(
        BigInteger, ForeignKey("bills.id", ondelete="CASCADE"), nullable=False
    )
    part_id = Column(
        BigInteger, ForeignKey("parts.id", ondelete="RESTRICT"), nullable=False
    )
    part_name_snapshot = Column(Text, nullable=False)
    part_number_snapshot = Column(Text, nullable=True)
    brand_snapshot = Column(Text, nullable=True)
    compatibility_snapshot = Column(Text, nullable=True)
    unit_snapshot = Column(Text, nullable=False, server_default="piece")
    quantity = Column(Integer, nullable=False)
    mrp_price = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    unit_price = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    discount_type = Column(Text, nullable=False, server_default="amount")
    discount_value = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    discount_amount = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    line_gross = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    line_total = Column(Numeric(12, 2), nullable=False, server_default="0.00")
    update_part_selling_price = Column(Boolean, nullable=False, server_default="false")
    sort_order = Column(Integer, nullable=False, server_default="0")
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    bill = relationship("Bill", back_populates="items")
    part = relationship("Part")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="bill_items_quantity_positive_check"),
        CheckConstraint("mrp_price >= 0.00", name="bill_items_mrp_non_negative_check"),
        CheckConstraint("unit_price >= 0.00", name="bill_items_unit_price_non_negative_check"),
        CheckConstraint(
            "discount_type IN ('amount', 'percent')",
            name="bill_items_discount_type_check",
        ),
        CheckConstraint("discount_value >= 0.00", name="bill_items_disc_val_non_negative_check"),
        CheckConstraint("discount_amount >= 0.00", name="bill_items_disc_amt_non_negative_check"),
        CheckConstraint("line_gross >= 0.00", name="bill_items_line_gross_non_negative_check"),
        CheckConstraint("line_total >= 0.00", name="bill_items_line_total_non_negative_check"),
        Index("idx_bill_items_bill_id", bill_id),
        Index("idx_bill_items_part_id", part_id),
    )
