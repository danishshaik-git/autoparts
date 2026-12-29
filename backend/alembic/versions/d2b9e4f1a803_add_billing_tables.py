"""add billing tables (shop_settings, bill_sequences, bills, bill_items) and stock_movements.bill_id

NO GST / NO tax fields — simple shop billing only.

Revision ID: d2b9e4f1a803
Revises: c7a1f4e82b10
Create Date: 2026-12-29 22:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d2b9e4f1a803"
down_revision: Union[str, None] = "c7a1f4e82b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shop_settings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("shop_name", sa.Text(), nullable=False, server_default="Galaxy AutoParts"),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column(
            "footer_note",
            sa.Text(),
            nullable=True,
            server_default="Thank you for your business!",
        ),
        sa.Column(
            "updated_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("btrim(shop_name) <> ''", name="shop_settings_name_not_empty_check"),
    )

    op.create_table(
        "bill_sequences",
        sa.Column("year", sa.Integer(), primary_key=True),
        sa.Column("last_number", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("last_number >= 0", name="bill_sequences_non_negative_check"),
    )

    op.create_table(
        "bills",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("bill_number", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("customer_name", sa.Text(), nullable=True),
        sa.Column("customer_phone", sa.Text(), nullable=True),
        sa.Column("vehicle_number", sa.Text(), nullable=True),
        sa.Column("subtotal", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("item_discount_total", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("overall_discount_type", sa.Text(), nullable=False, server_default="amount"),
        sa.Column("overall_discount_value", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("overall_discount_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("total_discount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("round_off_enabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("round_off_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("grand_total", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("payment_mode", sa.Text(), nullable=False, server_default="cash"),
        sa.Column("payment_details", sa.Text(), nullable=True),
        sa.Column("amount_paid", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("balance_due", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "finalized_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("finalized_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "voided_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("voided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("status IN ('draft', 'finalized', 'void')", name="bills_status_check"),
        sa.CheckConstraint(
            "overall_discount_type IN ('amount', 'percent')",
            name="bills_overall_discount_type_check",
        ),
        sa.CheckConstraint(
            "payment_mode IN ('cash', 'upi', 'card', 'credit', 'mixed')",
            name="bills_payment_mode_check",
        ),
        sa.CheckConstraint("subtotal >= 0.00", name="bills_subtotal_non_negative_check"),
        sa.CheckConstraint("item_discount_total >= 0.00", name="bills_item_disc_non_negative_check"),
        sa.CheckConstraint("overall_discount_value >= 0.00", name="bills_overall_disc_val_non_neg"),
        sa.CheckConstraint("overall_discount_amount >= 0.00", name="bills_overall_disc_amt_non_neg"),
        sa.CheckConstraint("total_discount >= 0.00", name="bills_total_discount_non_negative_check"),
        sa.CheckConstraint("grand_total >= 0.00", name="bills_grand_total_non_negative_check"),
        sa.CheckConstraint("amount_paid >= 0.00", name="bills_amount_paid_non_negative_check"),
        sa.CheckConstraint("balance_due >= 0.00", name="bills_balance_due_non_negative_check"),
    )
    op.create_index(
        "idx_bills_bill_number_unique",
        "bills",
        ["bill_number"],
        unique=True,
        postgresql_where=sa.text("bill_number IS NOT NULL"),
    )
    op.create_index("idx_bills_status", "bills", ["status"])
    op.create_index("idx_bills_created_at_desc", "bills", [sa.text("created_at DESC")])
    op.create_index("idx_bills_created_by", "bills", ["created_by_user_id"])
    op.create_index("idx_bills_customer_phone", "bills", ["customer_phone"])

    op.create_table(
        "bill_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column(
            "bill_id",
            sa.BigInteger(),
            sa.ForeignKey("bills.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "part_id",
            sa.BigInteger(),
            sa.ForeignKey("parts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("part_name_snapshot", sa.Text(), nullable=False),
        sa.Column("part_number_snapshot", sa.Text(), nullable=True),
        sa.Column("brand_snapshot", sa.Text(), nullable=True),
        sa.Column("compatibility_snapshot", sa.Text(), nullable=True),
        sa.Column("unit_snapshot", sa.Text(), nullable=False, server_default="piece"),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("mrp_price", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_type", sa.Text(), nullable=False, server_default="amount"),
        sa.Column("discount_value", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("discount_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("line_gross", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("update_part_selling_price", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("quantity > 0", name="bill_items_quantity_positive_check"),
        sa.CheckConstraint("mrp_price >= 0.00", name="bill_items_mrp_non_negative_check"),
        sa.CheckConstraint("unit_price >= 0.00", name="bill_items_unit_price_non_negative_check"),
        sa.CheckConstraint(
            "discount_type IN ('amount', 'percent')",
            name="bill_items_discount_type_check",
        ),
        sa.CheckConstraint("discount_value >= 0.00", name="bill_items_disc_val_non_negative_check"),
        sa.CheckConstraint("discount_amount >= 0.00", name="bill_items_disc_amt_non_negative_check"),
        sa.CheckConstraint("line_gross >= 0.00", name="bill_items_line_gross_non_negative_check"),
        sa.CheckConstraint("line_total >= 0.00", name="bill_items_line_total_non_negative_check"),
    )
    op.create_index("idx_bill_items_bill_id", "bill_items", ["bill_id"])
    op.create_index("idx_bill_items_part_id", "bill_items", ["part_id"])

    op.add_column(
        "stock_movements",
        sa.Column(
            "bill_id",
            sa.BigInteger(),
            sa.ForeignKey("bills.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("idx_stock_movements_bill_id", "stock_movements", ["bill_id"])


def downgrade() -> None:
    op.drop_index("idx_stock_movements_bill_id", table_name="stock_movements")
    op.drop_column("stock_movements", "bill_id")
    op.drop_index("idx_bill_items_part_id", table_name="bill_items")
    op.drop_index("idx_bill_items_bill_id", table_name="bill_items")
    op.drop_table("bill_items")
    op.drop_index("idx_bills_customer_phone", table_name="bills")
    op.drop_index("idx_bills_created_by", table_name="bills")
    op.drop_index("idx_bills_created_at_desc", table_name="bills")
    op.drop_index("idx_bills_status", table_name="bills")
    op.drop_index("idx_bills_bill_number_unique", table_name="bills")
    op.drop_table("bills")
    op.drop_table("bill_sequences")
    op.drop_table("shop_settings")
