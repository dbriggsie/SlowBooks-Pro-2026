"""UAE VAT codes on memorized bill lines

A memorized bill's line keeps its purchase VAT code (app/services/vat_codes.py)
so every bill entered from the template posts its VAT the same way: a monthly
software subscription stays a reverse charge. One nullable column on
memorized_transaction_lines, NULL on every line there is and on a US
company's books.

Idempotent (a database built by create_all already has it).

Revision ID: d4ae03c2d1de
Revises: d3ae02b6c1de
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4ae03c2d1de"
down_revision: Union[str, None] = "d3ae02b6c1de"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("memorized_transaction_lines",)
COLUMN = "vat_code"


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    names = insp.get_table_names()
    for table in TABLES:
        if table not in names:
            continue
        if COLUMN in {c["name"] for c in insp.get_columns(table)}:
            continue
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column(COLUMN, sa.String(2), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    names = insp.get_table_names()
    for table in TABLES:
        if table not in names:
            continue
        if COLUMN not in {c["name"] for c in insp.get_columns(table)}:
            continue
        with op.batch_alter_table(table) as batch:
            batch.drop_column(COLUMN)
