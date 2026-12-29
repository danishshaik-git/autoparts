"""Shop billing & printable receipt API endpoints (Task V4).

NO GST / NO tax fields — simple shop bill only.
All monetary calculations use Decimal via app.billing.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, selectinload

from app.auth import get_current_user, require_owner
from app.billing import ZERO, compute_bill_totals, compute_line_totals, q2
from app.database import get_db
from app.models import (
    Bill,
    BillItem,
    BillSequence,
    Part,
    ShopSettings,
    StockMovement,
    User,
)
from app.schemas import (
    BillItemRead,
    BillRead,
    BillStatus,
    BillSummaryItem,
    BillVoidRequest,
    BillWritePayload,
    PaginatedBills,
    PaymentMode,
    SalesPaymentBreakdown,
    SalesStaffBreakdown,
    SalesSummaryRead,
    SalesTopPart,
    ShopSettingsRead,
    ShopSettingsUpdate,
    SoldItemRow,
)

router = APIRouter(
    prefix="/api",
    tags=["billing"],
    dependencies=[Depends(get_current_user)],
)

SHOP_TIMEZONE = ZoneInfo("Asia/Kolkata")


def _ist_day_start_utc(d: date) -> datetime:
    """Return UTC instant for 00:00:00 Asia/Kolkata on the given business date."""
    return datetime.combine(d, time.min, tzinfo=SHOP_TIMEZONE).astimezone(timezone.utc)


def _get_or_default_shop_settings(db: Session) -> ShopSettingsRead:
    row = db.execute(select(ShopSettings).order_by(ShopSettings.id.asc()).limit(1)).scalar_one_or_none()
    if row is None:
        return ShopSettingsRead(
            shop_name="Galaxy AutoParts",
            address=None,
            phone=None,
            footer_note="Thank you for your business!",
            updated_at=None,
        )
    return ShopSettingsRead.model_validate(row)


def _next_bill_number(db: Session, when: datetime) -> str:
    """Atomically allocate the next sequential GA-YYYY-NNNN bill number."""
    year = when.year
    stmt = (
        pg_insert(BillSequence)
        .values(year=year, last_number=0)
        .on_conflict_do_nothing(index_elements=["year"])
    )
    db.execute(stmt)
    seq = db.execute(
        select(BillSequence).where(BillSequence.year == year).with_for_update()
    ).scalar_one()
    seq.last_number = int(seq.last_number) + 1
    db.flush()
    return f"GA-{year}-{seq.last_number:04d}"


def _serialize_bill_read(db: Session, bill: Bill) -> BillRead:
    settings = _get_or_default_shop_settings(db)
    return BillRead(
        id=bill.id,
        bill_number=bill.bill_number,
        status=bill.status,
        customer_name=bill.customer_name,
        customer_phone=bill.customer_phone,
        vehicle_number=bill.vehicle_number,
        subtotal=q2(bill.subtotal),
        item_discount_total=q2(bill.item_discount_total),
        overall_discount_type=bill.overall_discount_type,
        overall_discount_value=q2(bill.overall_discount_value),
        overall_discount_amount=q2(bill.overall_discount_amount),
        total_discount=q2(bill.total_discount),
        round_off_enabled=bool(bill.round_off_enabled),
        round_off_amount=q2(bill.round_off_amount),
        grand_total=q2(bill.grand_total),
        payment_mode=bill.payment_mode,
        payment_details=bill.payment_details,
        amount_paid=q2(bill.amount_paid),
        balance_due=q2(bill.balance_due),
        notes=bill.notes,
        created_by_username=bill.created_by.username if bill.created_by else "unknown",
        finalized_by_username=bill.finalized_by.username if bill.finalized_by else None,
        voided_by_username=bill.voided_by.username if bill.voided_by else None,
        created_at=bill.created_at,
        updated_at=bill.updated_at,
        finalized_at=bill.finalized_at,
        voided_at=bill.voided_at,
        void_reason=bill.void_reason,
        items=[BillItemRead.model_validate(item) for item in bill.items],
        shop_settings=settings,
    )


def _load_bill(db: Session, bill_id: int) -> Bill:
    bill = db.execute(
        select(Bill)
        .options(
            selectinload(Bill.items),
            selectinload(Bill.created_by),
            selectinload(Bill.finalized_by),
            selectinload(Bill.voided_by),
        )
        .where(Bill.id == bill_id)
    ).scalar_one_or_none()
    if bill is None:
        raise HTTPException(status_code=404, detail=f"Bill {bill_id} not found.")
    return bill


def _ensure_bill_access(bill: Bill, current_user: User) -> None:
    if current_user.role != "owner" and bill.created_by_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="You do not have access to this bill.")


def _apply_payload_to_bill(
    db: Session,
    bill: Bill,
    payload: BillWritePayload,
    current_user: User,
) -> None:
    if any(item.update_part_selling_price for item in payload.items) and current_user.role != "owner":
        raise HTTPException(
            status_code=403,
            detail="Only an owner can update master selling prices from a bill.",
        )

    part_ids = list({item.part_id for item in payload.items})
    parts = db.execute(select(Part).where(Part.id.in_(part_ids))).scalars().all()
    parts_by_id = {part.id: part for part in parts}

    missing_ids = [pid for pid in part_ids if pid not in parts_by_id]
    if missing_ids:
        raise HTTPException(
            status_code=404,
            detail=f"Part(s) not found: {', '.join(str(x) for x in missing_ids)}",
        )

    computed_lines = []
    new_items: list[BillItem] = []
    try:
        for idx, item_in in enumerate(payload.items):
            part = parts_by_id[item_in.part_id]
            line_calc = compute_line_totals(
                quantity=item_in.quantity,
                unit_price=item_in.unit_price,
                discount_type=item_in.discount_type,
                discount_value=item_in.discount_value,
            )
            computed_lines.append(line_calc)
            new_items.append(
                BillItem(
                    part_id=part.id,
                    part_name_snapshot=part.part_name,
                    part_number_snapshot=part.part_number,
                    brand_snapshot=part.brand,
                    compatibility_snapshot=part.compatibility_text,
                    unit_snapshot=part.unit or "piece",
                    quantity=line_calc.quantity,
                    mrp_price=q2(part.selling_price),
                    unit_price=line_calc.unit_price,
                    discount_type=line_calc.discount_type,
                    discount_value=line_calc.discount_value,
                    discount_amount=line_calc.discount_amount,
                    line_gross=line_calc.line_gross,
                    line_total=line_calc.line_total,
                    update_part_selling_price=bool(
                        item_in.update_part_selling_price and current_user.role == "owner"
                    ),
                    sort_order=idx,
                )
            )

        totals = compute_bill_totals(
            lines=computed_lines,
            overall_discount_type=payload.overall_discount_type,
            overall_discount_value=payload.overall_discount_value,
            round_off_enabled=payload.round_off_enabled,
            payment_mode=payload.payment_mode,
            amount_paid=payload.amount_paid,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    bill.customer_name = payload.customer_name
    bill.customer_phone = payload.customer_phone
    bill.vehicle_number = payload.vehicle_number
    bill.subtotal = totals.subtotal
    bill.item_discount_total = totals.item_discount_total
    bill.overall_discount_type = totals.overall_discount_type
    bill.overall_discount_value = totals.overall_discount_value
    bill.overall_discount_amount = totals.overall_discount_amount
    bill.total_discount = totals.total_discount
    bill.round_off_enabled = totals.round_off_enabled
    bill.round_off_amount = totals.round_off_amount
    bill.grand_total = totals.grand_total
    bill.payment_mode = payload.payment_mode
    bill.payment_details = payload.payment_details
    bill.amount_paid = totals.amount_paid
    bill.balance_due = totals.balance_due
    bill.notes = payload.notes

    bill.items.clear()
    db.flush()
    for item in new_items:
        bill.items.append(item)


# -- Shop Settings (owner write, all authenticated read) --


@router.get("/shop-settings", response_model=ShopSettingsRead)
def get_shop_settings(db: Session = Depends(get_db)):
    return _get_or_default_shop_settings(db)


@router.put("/shop-settings", response_model=ShopSettingsRead)
def update_shop_settings(
    payload: ShopSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_owner),
):
    row = db.execute(select(ShopSettings).order_by(ShopSettings.id.asc()).limit(1)).scalar_one_or_none()
    if row is None:
        row = ShopSettings(
            shop_name=payload.shop_name,
            address=payload.address,
            phone=payload.phone,
            footer_note=payload.footer_note,
            updated_by_user_id=current_user.id,
        )
        db.add(row)
    else:
        row.shop_name = payload.shop_name
        row.address = payload.address
        row.phone = payload.phone
        row.footer_note = payload.footer_note
        row.updated_by_user_id = current_user.id
    db.commit()
    db.refresh(row)
    return ShopSettingsRead.model_validate(row)


# -- Bill Draft / Update / Finalize / Void / Delete --


@router.post("/bills", response_model=BillRead, status_code=201)
def create_draft_bill(
    payload: BillWritePayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = Bill(status="draft", created_by_user_id=current_user.id)
    _apply_payload_to_bill(db, bill, payload, current_user)
    db.add(bill)
    db.commit()
    return _serialize_bill_read(db, _load_bill(db, bill.id))


@router.put("/bills/{bill_id}", response_model=BillRead)
def update_draft_bill(
    bill_id: int,
    payload: BillWritePayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = _load_bill(db, bill_id)
    _ensure_bill_access(bill, current_user)
    if bill.status != "draft":
        raise HTTPException(
            status_code=409,
            detail=f"Only draft bills can be edited (current status: {bill.status}).",
        )
    _apply_payload_to_bill(db, bill, payload, current_user)
    db.commit()
    return _serialize_bill_read(db, _load_bill(db, bill.id))


@router.delete("/bills/{bill_id}", status_code=204)
def delete_draft_bill(
    bill_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = _load_bill(db, bill_id)
    _ensure_bill_access(bill, current_user)
    if bill.status != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only draft bills can be deleted. Finalized bills must be voided by an owner.",
        )
    db.delete(bill)
    db.commit()
    return Response(status_code=204)


@router.post("/bills/{bill_id}/finalize", response_model=BillRead)
def finalize_bill(
    bill_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Lock the bill row first so duplicate concurrent finalizes serialize cleanly.
    bill = db.execute(
        select(Bill).where(Bill.id == bill_id).with_for_update()
    ).scalar_one_or_none()
    if bill is None:
        raise HTTPException(status_code=404, detail=f"Bill {bill_id} not found.")
    _ensure_bill_access(bill, current_user)

    # Idempotent finalize: already finalized returns current bill with no extra deduction.
    if bill.status == "finalized":
        return _serialize_bill_read(db, _load_bill(db, bill.id))

    if bill.status == "void":
        raise HTTPException(status_code=409, detail="Voided bills cannot be finalized.")

    items = db.execute(
        select(BillItem).where(BillItem.bill_id == bill.id).order_by(BillItem.sort_order, BillItem.id)
    ).scalars().all()
    if not items:
        raise HTTPException(status_code=422, detail="Cannot finalize a bill with no items.")

    # Aggregate required quantities per part_id (handles duplicate lines for same part).
    required_by_part: dict[int, int] = defaultdict(int)
    for item in items:
        required_by_part[item.part_id] += int(item.quantity)

    # Lock parts in ascending part_id order to prevent deadlocks under concurrent finalizes.
    locked_parts = db.execute(
        select(Part)
        .where(Part.id.in_(sorted(required_by_part.keys())))
        .order_by(Part.id.asc())
        .with_for_update()
    ).scalars().all()
    parts_by_id = {p.id: p for p in locked_parts}

    for part_id, req_qty in required_by_part.items():
        part = parts_by_id.get(part_id)
        if part is None:
            raise HTTPException(status_code=404, detail=f"Part {part_id} no longer exists.")
        if part.quantity < req_qty:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Insufficient stock for '{part.part_name}': "
                    f"available {part.quantity}, requested {req_qty}."
                ),
            )

    now = datetime.now(timezone.utc)
    bill_number = _next_bill_number(db, now)

    for item in items:
        part = parts_by_id[item.part_id]
        part.quantity = int(part.quantity) - int(item.quantity)
        db.add(
            StockMovement(
                part_id=part.id,
                movement_type="sale",
                quantity_change=-int(item.quantity),
                reason=f"Bill {bill_number}",
                note=f"Sold on bill {bill_number}" + (f" to {bill.customer_name}" if bill.customer_name else ""),
                bill_id=bill.id,
            )
        )
        if item.update_part_selling_price and current_user.role == "owner":
            part.selling_price = q2(item.unit_price)

    bill.bill_number = bill_number
    bill.status = "finalized"
    bill.finalized_by_user_id = current_user.id
    bill.finalized_at = now
    db.commit()
    return _serialize_bill_read(db, _load_bill(db, bill.id))


@router.post("/bills/{bill_id}/void", response_model=BillRead)
def void_bill(
    bill_id: int,
    payload: BillVoidRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_owner),
):
    bill = db.execute(
        select(Bill).where(Bill.id == bill_id).with_for_update()
    ).scalar_one_or_none()
    if bill is None:
        raise HTTPException(status_code=404, detail=f"Bill {bill_id} not found.")
    if bill.status == "void":
        raise HTTPException(status_code=409, detail="Bill is already voided.")
    if bill.status != "finalized":
        raise HTTPException(
            status_code=409,
            detail="Only finalized bills can be voided. Delete draft bills instead.",
        )

    items = db.execute(
        select(BillItem).where(BillItem.bill_id == bill.id).order_by(BillItem.sort_order, BillItem.id)
    ).scalars().all()
    part_ids = sorted({int(item.part_id) for item in items})
    locked_parts = db.execute(
        select(Part).where(Part.id.in_(part_ids)).order_by(Part.id.asc()).with_for_update()
    ).scalars().all()
    parts_by_id = {p.id: p for p in locked_parts}

    for item in items:
        part = parts_by_id.get(item.part_id)
        if part is None:
            continue
        part.quantity = int(part.quantity) + int(item.quantity)
        db.add(
            StockMovement(
                part_id=part.id,
                movement_type="return",
                quantity_change=int(item.quantity),
                reason=f"Void bill {bill.bill_number}",
                note=payload.reason,
                bill_id=bill.id,
            )
        )

    bill.status = "void"
    bill.voided_by_user_id = current_user.id
    bill.voided_at = datetime.now(timezone.utc)
    bill.void_reason = payload.reason
    db.commit()
    return _serialize_bill_read(db, _load_bill(db, bill.id))


# -- Bill Listing & Retrieval --


@router.get("/bills", response_model=PaginatedBills)
def list_bills(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    search: Optional[str] = Query(
        None,
        description="Search bill number, customer name/phone, vehicle number, or part name/number",
    ),
    status: Optional[BillStatus] = Query(None),
    payment_mode: Optional[PaymentMode] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    conditions = []
    if current_user.role != "owner":
        conditions.append(Bill.created_by_user_id == current_user.id)

    if status:
        conditions.append(Bill.status == status)
    if payment_mode:
        conditions.append(Bill.payment_mode == payment_mode)
    if date_from:
        conditions.append(Bill.created_at >= _ist_day_start_utc(date_from))
    if date_to:
        conditions.append(Bill.created_at < _ist_day_start_utc(date_to + timedelta(days=1)))

    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(
            or_(
                func.lower(Bill.bill_number).like(func.lower(term)),
                func.lower(Bill.customer_name).like(func.lower(term)),
                func.lower(Bill.customer_phone).like(func.lower(term)),
                func.lower(Bill.vehicle_number).like(func.lower(term)),
                exists().where(
                    and_(
                        BillItem.bill_id == Bill.id,
                        or_(
                            func.lower(BillItem.part_name_snapshot).like(func.lower(term)),
                            func.lower(BillItem.part_number_snapshot).like(func.lower(term)),
                        ),
                    )
                ),
            )
        )

    count_q = select(func.count()).select_from(Bill)
    list_q = (
        select(Bill)
        .options(selectinload(Bill.items), selectinload(Bill.created_by))
        .order_by(Bill.created_at.desc(), Bill.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        count_q = count_q.where(*conditions)
        list_q = list_q.where(*conditions)

    total = int(db.execute(count_q).scalar_one())
    bills = db.execute(list_q).scalars().all()
    items = [
        BillSummaryItem(
            id=b.id,
            bill_number=b.bill_number,
            status=b.status,
            customer_name=b.customer_name,
            customer_phone=b.customer_phone,
            vehicle_number=b.vehicle_number,
            item_count=len(b.items),
            subtotal=q2(b.subtotal),
            total_discount=q2(b.total_discount),
            round_off_amount=q2(b.round_off_amount),
            grand_total=q2(b.grand_total),
            payment_mode=b.payment_mode,
            amount_paid=q2(b.amount_paid),
            balance_due=q2(b.balance_due),
            created_by_username=b.created_by.username if b.created_by else "unknown",
            created_at=b.created_at,
            finalized_at=b.finalized_at,
            voided_at=b.voided_at,
            void_reason=b.void_reason,
        )
        for b in bills
    ]
    return PaginatedBills(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_next=(offset + len(items)) < total,
    )


@router.get("/bills/{bill_id}", response_model=BillRead)
def get_bill(
    bill_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    bill = _load_bill(db, bill_id)
    _ensure_bill_access(bill, current_user)
    return _serialize_bill_read(db, bill)


# -- Owner Sales Summary --


@router.get("/sales/summary", response_model=SalesSummaryRead)
def get_sales_summary(
    period: str = Query("today", pattern="^(today|week|month|all)$"),
    db: Session = Depends(get_db),
    _owner: User = Depends(require_owner),
):
    now_ist = datetime.now(SHOP_TIMEZONE)
    today_ist = now_ist.date()
    conditions = [Bill.status == "finalized"]

    if period == "today":
        start_utc = _ist_day_start_utc(today_ist)
        end_utc = _ist_day_start_utc(today_ist + timedelta(days=1))
        conditions.extend([Bill.finalized_at >= start_utc, Bill.finalized_at < end_utc])
    elif period == "week":
        start_utc = _ist_day_start_utc(today_ist - timedelta(days=6))
        conditions.append(Bill.finalized_at >= start_utc)
    elif period == "month":
        start_utc = _ist_day_start_utc(today_ist.replace(day=1))
        conditions.append(Bill.finalized_at >= start_utc)

    bills = db.execute(
        select(Bill)
        .options(selectinload(Bill.items), selectinload(Bill.created_by))
        .where(*conditions)
        .order_by(Bill.finalized_at.desc(), Bill.id.desc())
    ).scalars().all()

    total_sales = ZERO
    total_discount = ZERO
    total_collected = ZERO
    total_balance_due = ZERO

    payment_map: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), ZERO])
    staff_map: dict[str, list[Decimal]] = defaultdict(lambda: [Decimal("0"), ZERO])
    parts_map: dict[int, dict[str, object]] = {}
    credit_pending: list[BillSummaryItem] = []
    sold_items: list[SoldItemRow] = []

    for b in bills:
        gt = q2(b.grand_total)
        disc = q2(b.total_discount)
        paid = q2(b.amount_paid)
        bal = q2(b.balance_due)
        username = b.created_by.username if b.created_by else "unknown"

        total_sales = q2(total_sales + gt)
        total_discount = q2(total_discount + disc)
        total_collected = q2(total_collected + paid)
        total_balance_due = q2(total_balance_due + bal)

        payment_map[b.payment_mode][0] += 1
        payment_map[b.payment_mode][1] = q2(payment_map[b.payment_mode][1] + gt)

        staff_map[username][0] += 1
        staff_map[username][1] = q2(staff_map[username][1] + gt)

        if bal > ZERO:
            credit_pending.append(
                BillSummaryItem(
                    id=b.id,
                    bill_number=b.bill_number,
                    status=b.status,
                    customer_name=b.customer_name,
                    customer_phone=b.customer_phone,
                    vehicle_number=b.vehicle_number,
                    item_count=len(b.items),
                    subtotal=q2(b.subtotal),
                    total_discount=disc,
                    round_off_amount=q2(b.round_off_amount),
                    grand_total=gt,
                    payment_mode=b.payment_mode,
                    amount_paid=paid,
                    balance_due=bal,
                    created_by_username=username,
                    created_at=b.created_at,
                    finalized_at=b.finalized_at,
                )
            )

        for item in b.items:
            entry = parts_map.get(item.part_id)
            if entry is None:
                entry = {
                    "part_id": item.part_id,
                    "part_name": item.part_name_snapshot,
                    "part_number": item.part_number_snapshot,
                    "quantity_sold": 0,
                    "total_amount": ZERO,
                }
                parts_map[item.part_id] = entry
            entry["quantity_sold"] = int(entry["quantity_sold"]) + int(item.quantity)
            entry["total_amount"] = q2(entry["total_amount"] + q2(item.line_total))

            if len(sold_items) < 200:
                sold_items.append(
                    SoldItemRow(
                        bill_id=b.id,
                        bill_number=b.bill_number,
                        finalized_at=b.finalized_at,
                        part_name=item.part_name_snapshot,
                        part_number=item.part_number_snapshot,
                        quantity=int(item.quantity),
                        unit_price=q2(item.unit_price),
                        discount_amount=q2(item.discount_amount),
                        line_total=q2(item.line_total),
                        payment_mode=b.payment_mode,
                        billed_by_username=username,
                    )
                )

    top_parts = [
        SalesTopPart(**entry)
        for entry in sorted(
            parts_map.values(),
            key=lambda x: (-int(x["quantity_sold"]), -Decimal(x["total_amount"])),
        )[:10]
    ]

    payment_breakdown = [
        SalesPaymentBreakdown(
            payment_mode=mode,
            bill_count=int(vals[0]),
            total_amount=q2(vals[1]),
        )
        for mode, vals in sorted(payment_map.items(), key=lambda kv: (-Decimal(kv[1][1]), kv[0]))
    ]

    staff_breakdown = [
        SalesStaffBreakdown(
            username=uname,
            bill_count=int(vals[0]),
            total_sales=q2(vals[1]),
        )
        for uname, vals in sorted(staff_map.items(), key=lambda kv: (-Decimal(kv[1][1]), kv[0]))
    ]

    return SalesSummaryRead(
        period=period,
        bill_count=len(bills),
        total_sales=total_sales,
        total_discount=total_discount,
        total_collected=total_collected,
        total_balance_due=total_balance_due,
        payment_breakdown=payment_breakdown,
        top_parts=top_parts,
        staff_breakdown=staff_breakdown,
        credit_pending_bills=credit_pending,
        sold_items=sold_items,
    )
