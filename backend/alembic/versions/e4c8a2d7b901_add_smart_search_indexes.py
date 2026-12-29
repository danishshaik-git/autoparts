"""add smart search indexes (compact part number + guarded pg_trgm GIN indexes)

Revision ID: e4c8a2d7b901
Revises: d2b9e4f1a803
Create Date: 2026-12-29 23:35:00.000000

Guarded pg_trgm setup:
- Attempts CREATE EXTENSION IF NOT EXISTS pg_trgm inside a SAVEPOINT so restricted
  managed PostgreSQL environments never fail deployment.
- Only creates GIN trigram indexes when pg_trgm is installed.
- Always creates idx_parts_part_num_compact (standard btree, no extension needed).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e4c8a2d7b901"
down_revision: Union[str, None] = "d2b9e4f1a803"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must match PART_SEARCH_DOC_EXPR in app/search.py identically.
SEARCH_DOC_SQL = """(
    lower(coalesce(part_name, '')) || ' ' ||
    lower(coalesce(part_number, '')) || ' ' ||
    lower(coalesce(brand, '')) || ' ' ||
    lower(coalesce(part_type, '')) || ' ' ||
    lower(coalesce(compatibility_text, '')) || ' ' ||
    lower(coalesce(supplier_part_number, ''))
)"""


def _ensure_pg_trgm() -> bool:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return False
    exists = conn.execute(
        sa.text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
    ).scalar()
    if exists:
        return True
    try:
        with conn.begin_nested():
            conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    except Exception:
        return False
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
        ).scalar()
    )


def upgrade() -> None:
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_parts_part_num_compact "
            "ON parts (regexp_replace(lower(coalesce(part_number, '')), '[-_/., ]+', '', 'g'))"
        )
    )

    if _ensure_pg_trgm():
        op.execute(
            sa.text(
                f"CREATE INDEX IF NOT EXISTS idx_parts_search_trgm "
                f"ON parts USING gin ({SEARCH_DOC_SQL} gin_trgm_ops)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS idx_parts_part_name_trgm "
                "ON parts USING gin (lower(coalesce(part_name, '')) gin_trgm_ops)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS idx_parts_compat_trgm "
                "ON parts USING gin (lower(coalesce(compatibility_text, '')) gin_trgm_ops)"
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS idx_parts_compat_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_parts_part_name_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_parts_search_trgm"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_parts_part_num_compact"))
