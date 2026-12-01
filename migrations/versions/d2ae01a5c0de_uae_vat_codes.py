"""UAE VAT codes on sales lines

A UAE company's sales line says what kind of supply it is: SR standard
rated, ZR zero-rated, EX exempt or OS out of scope (app/services/vat_codes.py).
The VAT return needs the zero-rated and exempt sales apart, which the
taxable flag alone cannot say. One nullable column on invoice_lines (which
sales receipts share) and on credit_memo_lines: NULL on every line there is,
and always NULL on a US company's books. A UAE company's existing lines take
their code the next time they are saved.

Idempotent, table by table (a database built by create_all already has it).

Revision ID: d2ae01a5c0de
Revises: c1128e5a7d0f
Create Date: 2026-12-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d2ae01a5c0de"
down_revision: Union[str, None] = "c1128e5a7d0f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("invoice_lines", "credit_memo_lines")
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
