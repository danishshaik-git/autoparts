"""add large catalog fields and partial unique indexes to parts

Revision ID: c7a1f4e82b10
Revises: eb064823cd52
Create Date: 2026-12-29 19:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c7a1f4e82b10"
down_revision: Union[str, None] = "eb064823cd52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("parts", sa.Column("part_type", sa.Text(), nullable=True))
    op.add_column("parts", sa.Column("compatibility_text", sa.Text(), nullable=True))
    op.add_column(
        "parts",
        sa.Column("source", sa.Text(), server_default="manual", nullable=False),
    )
    op.add_column("parts", sa.Column("source_key", sa.Text(), nullable=True))

    op.alter_column("parts", "part_number", existing_type=sa.Text(), nullable=True)

    op.drop_constraint("parts_part_number_not_empty_check", "parts", type_="check")
    op.create_check_constraint(
        "parts_part_number_null_or_not_empty_check",
        "parts",
        "part_number IS NULL OR btrim(part_number) <> ''",
    )
    op.create_check_constraint(
        "parts_source_not_empty_check",
        "parts",
        "btrim(source) <> ''",
    )
    op.create_check_constraint(
        "parts_manual_part_number_required_check",
        "parts",
        "source <> 'manual' OR part_number IS NOT NULL",
    )

    op.drop_index("idx_parts_part_number_lower", table_name="parts")
    op.create_index(
        "idx_parts_manual_part_number_lower",
        "parts",
        [sa.text("lower(btrim(part_number))")],
        unique=True,
        postgresql_where=sa.text("source = 'manual' AND part_number IS NOT NULL"),
    )
    op.create_index(
        "idx_parts_source_key_unique",
        "parts",
        ["source_key"],
        unique=True,
        postgresql_where=sa.text("source_key IS NOT NULL"),
    )
    op.create_index(
        "idx_parts_part_number_nonuniq_lower",
        "parts",
        [sa.text("lower(btrim(part_number))")],
        unique=False,
    )
    op.create_index(
        "idx_parts_brand_lower",
        "parts",
        [sa.text("lower(brand)")],
        unique=False,
    )
    op.create_index(
        "idx_parts_part_type_lower",
        "parts",
        [sa.text("lower(part_type)")],
        unique=False,
    )
    op.create_index("idx_parts_source", "parts", ["source"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_parts_source", table_name="parts")
    op.drop_index("idx_parts_part_type_lower", table_name="parts")
    op.drop_index("idx_parts_brand_lower", table_name="parts")
    op.drop_index("idx_parts_part_number_nonuniq_lower", table_name="parts")
    op.drop_index("idx_parts_source_key_unique", table_name="parts")
    op.drop_index("idx_parts_manual_part_number_lower", table_name="parts")

    op.drop_constraint("parts_manual_part_number_required_check", "parts", type_="check")
    op.drop_constraint("parts_source_not_empty_check", "parts", type_="check")
    op.drop_constraint("parts_part_number_null_or_not_empty_check", "parts", type_="check")

    op.create_check_constraint(
        "parts_part_number_not_empty_check",
        "parts",
        "btrim(part_number) <> ''",
    )
    op.create_index(
        "idx_parts_part_number_lower",
        "parts",
        [sa.text("lower(btrim(part_number))")],
        unique=True,
    )

    op.alter_column("parts", "part_number", existing_type=sa.Text(), nullable=False)
    op.drop_column("parts", "source_key")
    op.drop_column("parts", "source")
    op.drop_column("parts", "compatibility_text")
    op.drop_column("parts", "part_type")
