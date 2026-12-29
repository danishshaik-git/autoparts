from datetime import datetime
from decimal import Decimal
from typing import List, Optional, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# -- Category schemas --


class CategoryCreate(BaseModel):
    name: str = Field(..., max_length=100)
    description: Optional[str] = Field(None, max_length=500)

    @field_validator("name")
    @classmethod
    def name_not_whitespace(cls, v: str) -> str:
        if v.strip() == "":
            raise ValueError("name must not be whitespace-only")
        return v.strip()


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=500)

    @field_validator("name")
    @classmethod
    def name_not_whitespace_if_provided(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v.strip() == "":
            raise ValueError("name must not be whitespace-only")
        return v


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# -- Supplier schemas --


class SupplierCreate(BaseModel):
    name: str = Field(..., max_length=100)
    contact_person: Optional[str] = Field(None, max_length=100)
    phone: Optional[str] = Field(None, max_length=32)
    email: Optional[str] = Field(None, max_length=254)
    gstin: Optional[str] = Field(None, min_length=15, max_length=15, pattern=r"^[0-9A-Z]{15}$")
    address: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = Field(None, max_length=500)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def name_not_whitespace(cls, v: str) -> str:
        if v.strip() == "":
            raise ValueError("name must not be whitespace-only")
        return v.strip()

    @field_validator("gstin", mode="before")
    @classmethod
    def gstin_normalize(cls, v):
        if v is not None and isinstance(v, str):
            return v.strip().upper() or None
        return v


class SupplierUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    contact_person: Optional[str] = Field(None, max_length=100)
    phone: Optional[str] = Field(None, max_length=32)
    email: Optional[str] = Field(None, max_length=254)
    gstin: Optional[str] = Field(None, min_length=15, max_length=15, pattern=r"^[0-9A-Z]{15}$")
    address: Optional[str] = Field(None, max_length=500)
    notes: Optional[str] = Field(None, max_length=500)
    is_active: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def name_not_whitespace_if_provided(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v.strip() == "":
            raise ValueError("name must not be whitespace-only")
        return v

    @field_validator("gstin", mode="before")
    @classmethod
    def gstin_normalize_if_provided(cls, v):
        if v is not None and isinstance(v, str):
            return v.strip().upper() or None
        return v


class SupplierRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    gstin: Optional[str] = None
    address: Optional[str] = None
    notes: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


# -- Vehicle schemas --


VALID_VEHICLE_TYPES = ("bike", "scooter", "moped", "three_wheeler", "other")


class VehicleCreate(BaseModel):
    make: str = Field(..., max_length=100)
    model: str = Field(..., max_length=100)
    variant: Optional[str] = Field(None, max_length=50)
    vehicle_type: str = Field(..., max_length=20)
    fuel_type: Optional[str] = Field(None, max_length=20)
    year_from: Optional[int] = Field(None, ge=1886, le=2200)
    year_to: Optional[int] = Field(None, ge=1886, le=2200)
    notes: Optional[str] = Field(None, max_length=500)

    @field_validator("vehicle_type")
    @classmethod
    def vehicle_type_must_be_valid(cls, v: str) -> str:
        if v.lower() not in VALID_VEHICLE_TYPES:
            raise ValueError(f"vehicle_type must be one of {list(VALID_VEHICLE_TYPES)}")
        return v.lower()

    @model_validator(mode="after")
    def year_range_valid(self) -> "VehicleCreate":
        if self.year_to is not None and self.year_from is not None and self.year_from > self.year_to:
            raise ValueError("year_from must not be greater than year_to")
        return self


class VehicleUpdate(BaseModel):
    make: Optional[str] = Field(None, max_length=100)
    model: Optional[str] = Field(None, max_length=100)
    variant: Optional[str] = Field(None, max_length=50)
    vehicle_type: Optional[str] = Field(None, max_length=20)
    fuel_type: Optional[str] = Field(None, max_length=20)
    year_from: Optional[int] = Field(None, ge=1886, le=2200)
    year_to: Optional[int] = Field(None, ge=1886, le=2200)
    notes: Optional[str] = Field(None, max_length=500)

    @field_validator("vehicle_type")
    @classmethod
    def vehicle_type_valid_if_provided(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v.lower() not in VALID_VEHICLE_TYPES:
            raise ValueError(f"vehicle_type must be one of {list(VALID_VEHICLE_TYPES)}")
        return v

    @model_validator(mode="after")
    def year_range_valid_if_both_provided(self) -> "VehicleUpdate":
        if self.year_to is not None and self.year_from is not None and self.year_from > self.year_to:
            raise ValueError("year_from must not be greater than year_to")
        return self


class VehicleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    make: str
    model: str
    variant: Optional[str] = None
    vehicle_type: str
    fuel_type: Optional[str] = None
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PartPrice(BaseModel):
    purchase_price: float
    selling_price: float


class PartStock(BaseModel):
    quantity: int
    minimum_stock: int
    unit: str
    rack_location: Optional[str] = None


class PartCompatibilitySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vehicle_id: int
    vehicle_summary: str


class PartRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    part_name: str
    part_number: Optional[str] = None
    brand: Optional[str] = None
    part_type: Optional[str] = None
    compatibility_text: Optional[str] = None
    source: str = "manual"
    source_key: Optional[str] = None
    category_id: int
    supplier_id: Optional[int] = None
    supplier_part_number: Optional[str] = None
    stock: PartStock
    purchase_price: Optional[float] = None
    selling_price: float
    notes: Optional[str] = None
    is_active: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    category_name: Optional[str] = None
    supplier_name: Optional[str] = None
    compatible_vehicle_ids: List[int] = []
    compatible_vehicle_summaries: List[str] = []
    stock_status: Literal["available", "low_stock", "out_of_stock"]


class CatalogFacetItem(BaseModel):
    value: str
    count: int


# -- Inventory summary schema --


class InventorySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_parts: int
    available: int
    low_stock: int
    out_of_stock: int
    estimated_reorder_cost: Optional[float] = None


# -- Pagination schemas --


class PaginationParams(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    limit: int = Field(default=100, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class PaginatedParts(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: List[PartRead]
    total: int
    limit: int
    offset: int
    has_next: bool
    search_relaxed: bool = False


# -- Endpoint response schemas --


class ApiResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    success: bool = True
    data: dict
    message: Optional[str] = None


class ErrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    success: bool = False
    detail: str


# -- Part write schemas (Task D2) --


VALID_PART_UNITS = ("piece", "pair", "set", "kit", "bottle", "pack", "roll")


def _dedupe_preserve_order(values: List[int]) -> List[int]:
    seen = set()
    result: List[int] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


class PartCreate(BaseModel):
    part_name: str = Field(..., max_length=255)
    part_number: str = Field(..., max_length=100)
    brand: Optional[str] = Field(None, max_length=100)
    part_type: Optional[str] = Field(None, max_length=255)
    compatibility_text: Optional[str] = Field(None, max_length=10000)
    category_id: int
    supplier_id: Optional[int] = None
    supplier_part_number: Optional[str] = Field(None, max_length=100)
    quantity: int = Field(default=0, ge=0)
    minimum_stock: int = Field(default=0, ge=0)
    unit: str = Field(default="piece", max_length=32)
    rack_location: Optional[str] = Field(None, max_length=100)
    purchase_price: Decimal = Field(default=Decimal("0.00"), ge=0)
    selling_price: Decimal = Field(default=Decimal("0.00"), ge=0)
    notes: Optional[str] = Field(None, max_length=1000)
    is_active: bool = True
    compatible_vehicle_ids: List[int] = Field(default_factory=list)

    @field_validator("part_name", "part_number")
    @classmethod
    def required_text_not_blank(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("must not be empty or whitespace-only")
        return trimmed

    @field_validator("unit")
    @classmethod
    def validate_unit(cls, v: str) -> str:
        trimmed = v.strip().lower()
        if not trimmed:
            raise ValueError("unit must not be empty or whitespace-only")
        if trimmed not in VALID_PART_UNITS:
            raise ValueError(f"unit must be one of: {', '.join(VALID_PART_UNITS)}")
        return trimmed

    @field_validator("brand", "part_type", "compatibility_text", "supplier_part_number", "rack_location", "notes", mode="before")
    @classmethod
    def normalize_optional_text(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed if trimmed else None
        return v

    @field_validator("purchase_price", "selling_price")
    @classmethod
    def quantize_price(cls, v: Decimal) -> Decimal:
        return v.quantize(Decimal("0.01"))

    @field_validator("compatible_vehicle_ids")
    @classmethod
    def dedupe_vehicle_ids(cls, v: List[int]) -> List[int]:
        return _dedupe_preserve_order(v)


class PartUpdate(BaseModel):
    part_name: Optional[str] = Field(None, max_length=255)
    part_number: Optional[str] = Field(None, max_length=100)
    brand: Optional[str] = Field(None, max_length=100)
    part_type: Optional[str] = Field(None, max_length=255)
    compatibility_text: Optional[str] = Field(None, max_length=10000)
    category_id: Optional[int] = None
    supplier_id: Optional[int] = None
    supplier_part_number: Optional[str] = Field(None, max_length=100)
    quantity: Optional[int] = Field(None, ge=0)
    minimum_stock: Optional[int] = Field(None, ge=0)
    unit: Optional[str] = Field(None, max_length=32)
    rack_location: Optional[str] = Field(None, max_length=100)
    purchase_price: Optional[Decimal] = Field(None, ge=0)
    selling_price: Optional[Decimal] = Field(None, ge=0)
    notes: Optional[str] = Field(None, max_length=1000)
    is_active: Optional[bool] = None
    compatible_vehicle_ids: Optional[List[int]] = None

    @field_validator("part_name", "part_number")
    @classmethod
    def required_text_not_blank_if_provided(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            raise ValueError("must not be null")
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("must not be empty or whitespace-only")
        return trimmed

    @field_validator("category_id", "quantity", "minimum_stock", "is_active")
    @classmethod
    def non_nullable_fields(cls, v):
        if v is None:
            raise ValueError("must not be null")
        return v

    @field_validator("unit")
    @classmethod
    def validate_unit_if_provided(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            raise ValueError("unit must not be null")
        trimmed = v.strip().lower()
        if not trimmed:
            raise ValueError("unit must not be empty or whitespace-only")
        if trimmed not in VALID_PART_UNITS:
            raise ValueError(f"unit must be one of: {', '.join(VALID_PART_UNITS)}")
        return trimmed

    @field_validator("brand", "part_type", "compatibility_text", "supplier_part_number", "rack_location", "notes", mode="before")
    @classmethod
    def normalize_optional_text(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed if trimmed else None
        return v

    @field_validator("purchase_price", "selling_price")
    @classmethod
    def quantize_price_if_provided(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        if v is None:
            raise ValueError("price must not be null")
        return v.quantize(Decimal("0.01"))

    @field_validator("compatible_vehicle_ids")
    @classmethod
    def validate_vehicle_ids_if_provided(cls, v: Optional[List[int]]) -> Optional[List[int]]:
        if v is None:
            raise ValueError("compatible_vehicle_ids must not be null")
        return _dedupe_preserve_order(v)


# -- Stock movement schemas (Task D3) --


StockMovementType = Literal["stock_in", "sale", "return", "damage", "adjustment"]


class StockMovementCreate(BaseModel):
    quantity_change: int
    movement_type: StockMovementType
    reason: Optional[str] = Field(None, max_length=255)
    note: Optional[str] = Field(None, max_length=1000)

    @field_validator("quantity_change")
    @classmethod
    def quantity_change_nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("quantity_change must not be 0")
        return v

    @field_validator("reason", "note", mode="before")
    @classmethod
    def normalize_optional_text(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed if trimmed else None
        return v

    @model_validator(mode="after")
    def validate_sign_for_movement_type(self) -> "StockMovementCreate":
        if self.movement_type in ("stock_in", "return") and self.quantity_change <= 0:
            raise ValueError(
                f"quantity_change must be positive for movement_type '{self.movement_type}'"
            )
        if self.movement_type in ("sale", "damage") and self.quantity_change >= 0:
            raise ValueError(
                f"quantity_change must be negative for movement_type '{self.movement_type}'"
            )
        return self


class StockMovementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    part_id: int
    movement_type: StockMovementType
    quantity_change: int
    reason: Optional[str] = None
    note: Optional[str] = None
    created_at: Optional[datetime] = None


class StockAdjustmentResponse(BaseModel):
    movement: StockMovementRead
    part: PartRead
    previous_quantity: int
    new_quantity: int


class PaginatedStockMovements(BaseModel):
    items: List[StockMovementRead]
    total: int
    limit: int
    offset: int
    has_next: bool


# -- Auth schemas (Task G1) --


UserRole = Literal["owner", "staff"]


class LoginRequest(BaseModel):
    username: str = Field(..., max_length=100)
    password: str = Field(..., min_length=1, max_length=256)

    @field_validator("username")
    @classmethod
    def trim_username(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("username must not be empty")
        return trimmed


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    username: str
    role: UserRole


# -- Shop billing schemas (Task V4 — NO GST / NO tax fields) --


DiscountType = Literal["amount", "percent"]
PaymentMode = Literal["cash", "upi", "card", "credit", "mixed"]
BillStatus = Literal["draft", "finalized", "void"]


class ShopSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    shop_name: str
    address: Optional[str] = None
    phone: Optional[str] = None
    footer_note: Optional[str] = None
    updated_at: Optional[datetime] = None


class ShopSettingsUpdate(BaseModel):
    shop_name: str = Field(..., max_length=150)
    address: Optional[str] = Field(None, max_length=400)
    phone: Optional[str] = Field(None, max_length=60)
    footer_note: Optional[str] = Field(None, max_length=300)

    @field_validator("shop_name")
    @classmethod
    def shop_name_not_blank(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("shop_name must not be empty")
        return trimmed

    @field_validator("address", "phone", "footer_note", mode="before")
    @classmethod
    def normalize_optional_shop_text(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed if trimmed else None
        return v


class BillItemInput(BaseModel):
    part_id: int
    quantity: int = Field(..., gt=0)
    unit_price: Decimal = Field(..., ge=0)
    discount_type: DiscountType = "amount"
    discount_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    update_part_selling_price: bool = False


class BillWritePayload(BaseModel):
    customer_name: Optional[str] = Field(None, max_length=150)
    customer_phone: Optional[str] = Field(None, max_length=32)
    vehicle_number: Optional[str] = Field(None, max_length=40)
    overall_discount_type: DiscountType = "amount"
    overall_discount_value: Decimal = Field(default=Decimal("0.00"), ge=0)
    round_off_enabled: bool = False
    payment_mode: PaymentMode = "cash"
    payment_details: Optional[str] = Field(None, max_length=200)
    amount_paid: Optional[Decimal] = Field(default=None, ge=0)
    notes: Optional[str] = Field(None, max_length=500)
    items: List[BillItemInput] = Field(..., min_length=1, max_length=200)

    @field_validator("customer_name", "customer_phone", "vehicle_number", "payment_details", "notes", mode="before")
    @classmethod
    def normalize_optional_bill_text(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed if trimmed else None
        return v


class BillItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    part_id: int
    part_name_snapshot: str
    part_number_snapshot: Optional[str] = None
    brand_snapshot: Optional[str] = None
    compatibility_snapshot: Optional[str] = None
    unit_snapshot: str
    quantity: int
    mrp_price: Decimal
    unit_price: Decimal
    discount_type: DiscountType
    discount_value: Decimal
    discount_amount: Decimal
    line_gross: Decimal
    line_total: Decimal
    update_part_selling_price: bool
    sort_order: int


class BillSummaryItem(BaseModel):
    id: int
    bill_number: Optional[str] = None
    status: BillStatus
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    vehicle_number: Optional[str] = None
    item_count: int
    subtotal: Decimal
    total_discount: Decimal
    round_off_amount: Decimal
    grand_total: Decimal
    payment_mode: PaymentMode
    amount_paid: Decimal
    balance_due: Decimal
    created_by_username: str
    created_at: Optional[datetime] = None
    finalized_at: Optional[datetime] = None
    voided_at: Optional[datetime] = None
    void_reason: Optional[str] = None


class PaginatedBills(BaseModel):
    items: List[BillSummaryItem]
    total: int
    limit: int
    offset: int
    has_next: bool


class BillRead(BaseModel):
    id: int
    bill_number: Optional[str] = None
    status: BillStatus
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    vehicle_number: Optional[str] = None
    subtotal: Decimal
    item_discount_total: Decimal
    overall_discount_type: DiscountType
    overall_discount_value: Decimal
    overall_discount_amount: Decimal
    total_discount: Decimal
    round_off_enabled: bool
    round_off_amount: Decimal
    grand_total: Decimal
    payment_mode: PaymentMode
    payment_details: Optional[str] = None
    amount_paid: Decimal
    balance_due: Decimal
    notes: Optional[str] = None
    created_by_username: str
    finalized_by_username: Optional[str] = None
    voided_by_username: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    finalized_at: Optional[datetime] = None
    voided_at: Optional[datetime] = None
    void_reason: Optional[str] = None
    items: List[BillItemRead]
    shop_settings: ShopSettingsRead


class BillVoidRequest(BaseModel):
    reason: str = Field(..., max_length=300)

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, v: str) -> str:
        trimmed = v.strip()
        if not trimmed:
            raise ValueError("Void reason is required.")
        return trimmed


class SalesPaymentBreakdown(BaseModel):
    payment_mode: PaymentMode
    bill_count: int
    total_amount: Decimal


class SalesTopPart(BaseModel):
    part_id: int
    part_name: str
    part_number: Optional[str] = None
    quantity_sold: int
    total_amount: Decimal


class SalesStaffBreakdown(BaseModel):
    username: str
    bill_count: int
    total_sales: Decimal


class SoldItemRow(BaseModel):
    bill_id: int
    bill_number: Optional[str] = None
    finalized_at: Optional[datetime] = None
    part_name: str
    part_number: Optional[str] = None
    quantity: int
    unit_price: Decimal
    discount_amount: Decimal
    line_total: Decimal
    payment_mode: PaymentMode
    billed_by_username: str


class SalesSummaryRead(BaseModel):
    period: str
    bill_count: int
    total_sales: Decimal
    total_discount: Decimal
    total_collected: Decimal
    total_balance_due: Decimal
    payment_breakdown: List[SalesPaymentBreakdown]
    top_parts: List[SalesTopPart]
    staff_breakdown: List[SalesStaffBreakdown]
    credit_pending_bills: List[BillSummaryItem]
    sold_items: List[SoldItemRow]
