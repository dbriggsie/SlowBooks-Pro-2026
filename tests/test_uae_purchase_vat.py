"""VAT on a UAE company's purchases (app/services/vat_codes.py).

  SR  5% the supplier charged, reclaimable: the cost is the net, the VAT is
      input VAT on 1250 VAT Recoverable (VAT 201 box 9)
  RC  reverse charge on a service bought abroad: DR 1250 / CR 2200 at 5%,
      nil to pay (boxes 3 and 10)
  NV  no VAT: the cost alone
  BL  5% charged but not reclaimable: it stays in the cost

A US company's bill posts as it always has: its tax is part of the cost.
"""

from decimal import Decimal

import pytest

from app.models.accounts import Account
from app.models.bills import Bill
from app.models.transactions import Transaction, TransactionLine
from app.models.vendor_credits import VendorCredit
from app.services import country
from app.services.settings_service import set_setting


@pytest.fixture
def uae(db_session, seed_accounts):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    db_session.commit()
    return seed_accounts


def _vendor(client, name, country_code=None):
    body = {"name": name}
    if country_code:
        body["country"] = country_code
    r = client.post("/api/vendors", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _bill(client, vendor_id, lines, **extra):
    r = client.post(
        "/api/bills",
        json={"vendor_id": vendor_id, "date": "2026-11-30", "lines": lines, **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _posting(db, source_type, source_id):
    """{account number: debit - credit} of a document's journal."""
    db.expire_all()
    txn = (
        db.query(Transaction)
        .filter(
            Transaction.source_type == source_type, Transaction.source_id == source_id
        )
        .one()
    )
    out = {}
    for ln in db.query(TransactionLine).filter(
        TransactionLine.transaction_id == txn.id
    ):
        number = db.get(Account, ln.account_id).account_number
        out[number] = out.get(number, Decimal("0")) + (ln.debit or 0) - (ln.credit or 0)
    return {k: v for k, v in out.items() if v != 0}


def _line(uae, account="6500", amount=1000, code=None, **extra):
    line = {
        "account_id": uae[account].id,
        "description": "x",
        "amount": amount,
        **extra,
    }
    if code:
        line["vat_code"] = code
    return line


# --- the codes ----------------------------------------------------------------


def test_no_rate_sent_takes_the_company_s_vat_rate(client, uae):
    vendor = _vendor(client, "Abu Dhabi Office Rentals LLC")
    bill = _bill(client, vendor, [_line(uae, code="SR")])
    assert Decimal(bill["tax_amount"]) == Decimal("50.00")
    assert Decimal(bill["total"]) == Decimal("1050.00")
    assert bill["lines"][0]["vat_code"] == "SR"


@pytest.mark.parametrize(
    "code,expected",
    [
        (
            "SR",
            {
                "6500": Decimal("1000.00"),
                "1250": Decimal("50.00"),
                "2000": Decimal("-1050.00"),
            },
        ),
        ("BL", {"6500": Decimal("1050.00"), "2000": Decimal("-1050.00")}),
        ("NV", {"6500": Decimal("1000.00"), "2000": Decimal("-1000.00")}),
        (
            "RC",
            {
                "6500": Decimal("1000.00"),
                "1250": Decimal("50.00"),
                "2200": Decimal("-50.00"),
                "2000": Decimal("-1000.00"),
            },
        ),
    ],
)
def test_each_code_posts_its_way(client, db_session, uae, code, expected):
    vendor = _vendor(client, f"Supplier {code}")
    bill = _bill(client, vendor, [_line(uae, code=code)])
    assert _posting(db_session, "bill", bill["id"]) == expected
    assert db_session.get(Bill, bill["id"]).lines[0].vat_code == code


def test_a_usd_reverse_charge_is_counted_in_aed(client, db_session, uae):
    aws = _vendor(client, "Amazon Web Services", "US")
    bill = _bill(
        client,
        aws,
        [_line(uae, account="6700", amount=1000, code="RC")],
        currency="USD",
        exchange_rate="3.6725",
    )
    assert Decimal(bill["tax_amount"]) == 0
    assert _posting(db_session, "bill", bill["id"]) == {
        "6700": Decimal("3672.50"),
        "1250": Decimal("183.63"),
        "2200": Decimal("-183.63"),
        "2000": Decimal("-3672.50"),
    }


def test_a_mixed_bill_taxes_only_its_vat_lines(client, db_session, uae):
    vendor = _vendor(client, "Mixed Supplier")
    bill = _bill(
        client,
        vendor,
        [
            _line(uae, account="6500", amount=1000, code="SR"),
            _line(uae, account="6400", amount=200, code="NV"),
        ],
    )
    assert Decimal(bill["tax_amount"]) == Decimal("50.00")
    assert _posting(db_session, "bill", bill["id"]) == {
        "6500": Decimal("1000.00"),
        "6400": Decimal("200.00"),
        "1250": Decimal("50.00"),
        "2000": Decimal("-1250.00"),
    }


def test_a_line_with_no_code_follows_the_bill(client, db_session, uae):
    vendor = _vendor(client, "Old Style Supplier")
    taxed = _bill(client, vendor, [_line(uae)], tax_rate=0.05)
    untaxed = _bill(client, vendor, [_line(uae)], bill_number="B-2")
    assert db_session.get(Bill, taxed["id"]).lines[0].vat_code == "SR"
    assert db_session.get(Bill, untaxed["id"]).lines[0].vat_code == "NV"
    assert _posting(db_session, "bill", taxed["id"])["1250"] == Decimal("50.00")


def test_an_edit_that_keeps_the_lines_posts_them_the_same(client, db_session, uae):
    aws = _vendor(client, "Amazon Web Services", "US")
    bill = _bill(client, aws, [_line(uae, code="RC")])
    before = _posting(db_session, "bill", bill["id"])
    r = client.put(
        f"/api/bills/{bill['id']}", json={"ref_number": "INV-77", "class_id": None}
    )
    assert r.status_code == 200, r.text
    assert _posting(db_session, "bill", bill["id"]) == before
    assert db_session.get(Bill, bill["id"]).lines[0].vat_code == "RC"


def test_a_code_that_is_not_one_is_refused(client, uae):
    vendor = _vendor(client, "Somebody")
    r = client.post(
        "/api/bills",
        json={
            "vendor_id": vendor,
            "date": "2026-11-30",
            "lines": [_line(uae, code="ZR")],
        },
    )
    assert r.status_code == 422


def test_a_us_company_s_bill_posts_as_it_always_has(client, db_session, seed_accounts):
    vendor = _vendor(client, "Local Supplier")
    bill = _bill(client, vendor, [_line(seed_accounts)], tax_rate=0.05)
    assert _posting(db_session, "bill", bill["id"]) == {
        "6500": Decimal("1050.00"),
        "2000": Decimal("-1050.00"),
    }
    assert db_session.get(Bill, bill["id"]).lines[0].vat_code is None


# --- a supplier's credit note -------------------------------------------------


def test_a_credit_note_gives_back_its_input_vat(client, db_session, uae):
    vendor = _vendor(client, "Abu Dhabi Office Rentals LLC")
    r = client.post(
        "/api/vendor-credits",
        json={
            "vendor_id": vendor,
            "date": "2026-11-30",
            "lines": [
                {
                    "account_id": uae["6500"].id,
                    "description": "refund",
                    "quantity": 1,
                    "rate": 100,
                    "vat_code": "SR",
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["tax_amount"]) == Decimal("5.00")
    assert _posting(db_session, "vendor_credit", r.json()["id"]) == {
        "6500": Decimal("-100.00"),
        "1250": Decimal("-5.00"),
        "2000": Decimal("105.00"),
    }
    assert db_session.get(VendorCredit, r.json()["id"]).lines[0].vat_code == "SR"


# --- the migration ------------------------------------------------------------


def test_the_migration_adds_the_column_and_walks_back(tmp_path):
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    db = tmp_path / "pvat.db"
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.attributes["database_url"] = "sqlite:///" + db.as_posix()
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["d4ae03c2d1de"]
    assert script.get_revision("d3ae02b6c1de").down_revision == "d2ae01a5c0de"
    command.upgrade(cfg, "d2ae01a5c0de")
    command.upgrade(cfg, "d3ae02b6c1de")  # its own step (#770)

    def cols(table):
        with sqlite3.connect(db) as conn:
            return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}

    assert "vat_code" in cols("bill_lines") and "vat_code" in cols(
        "vendor_credit_lines"
    )
    command.downgrade(cfg, "d2ae01a5c0de")
    assert "vat_code" not in cols("bill_lines")
    assert "vat_code" not in cols("vendor_credit_lines")
