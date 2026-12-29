"""Pure Decimal money calculations for Galaxy AutoParts shop billing.

NO GST / NO tax fields — simple shop bill only.
All calculations use Decimal with ROUND_HALF_UP (never float).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")
ONE_HUNDRED = Decimal("100.00")


def q2(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ComputedBillLine:
    quantity: int
    unit_price: Decimal
    discount_type: str
    discount_value: Decimal
    line_gross: Decimal
    discount_amount: Decimal
    line_total: Decimal


@dataclass(frozen=True)
class ComputedBillTotals:
    subtotal: Decimal
    item_discount_total: Decimal
    overall_discount_type: str
    overall_discount_value: Decimal
    overall_discount_amount: Decimal
    total_discount: Decimal
    round_off_enabled: bool
    round_off_amount: Decimal
    grand_total: Decimal
    amount_paid: Decimal
    balance_due: Decimal


def compute_line_totals(
    *,
    quantity: int,
    unit_price: Decimal,
    discount_type: str = "amount",
    discount_value: Decimal = ZERO,
) -> ComputedBillLine:
    if quantity <= 0:
        raise ValueError("Line quantity must be greater than 0.")
    price = q2(unit_price)
    if price < ZERO:
        raise ValueError("Unit price cannot be negative.")
    disc_type = (discount_type or "amount").strip().lower()
    if disc_type not in ("amount", "percent"):
        raise ValueError("discount_type must be 'amount' or 'percent'.")
    disc_val = q2(discount_value)
    if disc_val < ZERO:
        raise ValueError("Line discount cannot be negative.")

    line_gross = q2(price * quantity)
    if disc_type == "percent":
        if disc_val > ONE_HUNDRED:
            raise ValueError("Line discount percentage cannot exceed 100%.")
        discount_amount = q2(line_gross * disc_val / Decimal("100"))
    else:
        if disc_val > line_gross:
            raise ValueError("Line discount amount cannot exceed line gross total.")
        discount_amount = disc_val

    line_total = q2(line_gross - discount_amount)
    if line_total < ZERO:
        raise ValueError("Line total cannot be negative.")

    return ComputedBillLine(
        quantity=quantity,
        unit_price=price,
        discount_type=disc_type,
        discount_value=disc_val,
        line_gross=line_gross,
        discount_amount=discount_amount,
        line_total=line_total,
    )


def compute_bill_totals(
    *,
    lines: list[ComputedBillLine],
    overall_discount_type: str = "amount",
    overall_discount_value: Decimal = ZERO,
    round_off_enabled: bool = False,
    payment_mode: str = "cash",
    amount_paid: Decimal | None = None,
) -> ComputedBillTotals:
    subtotal = q2(sum((ln.line_gross for ln in lines), ZERO))
    item_discount_total = q2(sum((ln.discount_amount for ln in lines), ZERO))
    after_item_discount = q2(subtotal - item_discount_total)

    disc_type = (overall_discount_type or "amount").strip().lower()
    if disc_type not in ("amount", "percent"):
        raise ValueError("overall_discount_type must be 'amount' or 'percent'.")
    disc_val = q2(overall_discount_value)
    if disc_val < ZERO:
        raise ValueError("Overall discount cannot be negative.")

    if disc_type == "percent":
        if disc_val > ONE_HUNDRED:
            raise ValueError("Overall discount percentage cannot exceed 100%.")
        overall_discount_amount = q2(after_item_discount * disc_val / Decimal("100"))
    else:
        if disc_val > after_item_discount:
            raise ValueError("Overall discount amount cannot exceed bill subtotal after item discounts.")
        overall_discount_amount = disc_val

    total_discount = q2(item_discount_total + overall_discount_amount)
    net_before_round = q2(after_item_discount - overall_discount_amount)
    if net_before_round < ZERO:
        raise ValueError("Final bill total cannot be negative.")

    if round_off_enabled:
        grand_total = q2(net_before_round.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        round_off_amount = q2(grand_total - net_before_round)
    else:
        grand_total = net_before_round
        round_off_amount = ZERO

    if grand_total < ZERO:
        raise ValueError("Final bill total cannot be negative.")

    mode = (payment_mode or "cash").strip().lower()
    if amount_paid is None:
        paid = ZERO if mode == "credit" else grand_total
    else:
        paid = q2(amount_paid)
        if paid < ZERO:
            raise ValueError("Amount paid cannot be negative.")

    balance_due = q2(grand_total - paid) if grand_total > paid else ZERO

    return ComputedBillTotals(
        subtotal=subtotal,
        item_discount_total=item_discount_total,
        overall_discount_type=disc_type,
        overall_discount_value=disc_val,
        overall_discount_amount=overall_discount_amount,
        total_discount=total_discount,
        round_off_enabled=bool(round_off_enabled),
        round_off_amount=round_off_amount,
        grand_total=grand_total,
        amount_paid=paid,
        balance_due=balance_due,
    )
