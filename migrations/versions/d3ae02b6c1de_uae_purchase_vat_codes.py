"""UAE VAT codes on purchase lines

A UAE company's bill line and supplier credit line say how their VAT posts:
SR 5% reclaimable (input VAT on 1250), RC reverse charge, NV no VAT, BL 5%
not reclaimable (app/services/vat_codes.py). One nullable column on
bill_lines and on vendor_credit_lines: NULL on every line there is, and
always NULL on a US company's books, whose purchases post as they always
have.

Idempotent, table by table (a database built by create_all already has it).

Revision ID: d3ae02b6c1de
Revises: d2ae01a5c0de
Create Date: 2026-12-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d3ae02b6c1de"
down_revision: Union[str, None] = "d2ae01a5c0de"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("bill_lines", "vendor_credit_lines")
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
