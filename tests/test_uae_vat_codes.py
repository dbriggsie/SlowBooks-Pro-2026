"""UAE VAT codes on sales lines (app/services/vat_codes.py): SR standard
rated, ZR zero-rated, EX exempt, OS out of scope.

The money is the taxable flag's, as it always was; the code says which kind
of untaxed supply a line is, which the VAT return needs. A code sent with a
line sets the flag, a line saved without one takes the code its flag and its
customer say, and the two never disagree. A US company's lines carry none.
"""

from decimal import Decimal

import pytest

from app.models.credit_memos import CreditMemo
from app.models.invoices import Invoice
from app.services import country, pdf_service, vat_codes
from app.services.settings_service import get_all_settings, set_setting

TRN = "100234567890003"


@pytest.fixture
def uae(db_session, seed_accounts):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    set_setting(db_session, "company_tax_id", TRN)
    db_session.commit()
    return db_session


def _customer(client, name, bill_country=None, **extra):
    body = {"name": name, **extra}
    if bill_country is not None:
        body["bill_country"] = bill_country
    r = client.post("/api/customers", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _invoice(client, customer_id, lines, **extra):
    r = client.post(
        "/api/invoices",
        json={
            "customer_id": customer_id,
            "date": "2026-11-30",
            "lines": lines,
            **extra,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _codes(db, invoice_id):
    db.expire_all()
    inv = db.get(Invoice, invoice_id)
    return [
        (ln.vat_code, ln.is_taxable)
        for ln in sorted(inv.lines, key=lambda x: x.line_order)
    ]


# --- the rules ---------------------------------------------------------------


@pytest.mark.parametrize(
    "typed,code", [("sr", "SR"), (" zr ", "ZR"), ("", None), (None, None)]
)
def test_a_code_is_read_any_case(typed, code):
    assert vat_codes.normalize_vat_code(typed) == code


def test_a_word_that_is_not_a_code_is_refused():
    with pytest.raises(vat_codes.VatCodeError):
        vat_codes.normalize_vat_code("VAT")


@pytest.mark.parametrize(
    "taxable,abroad,given,code",
    [
        (True, False, None, "SR"),
        (True, True, None, "SR"),
        (False, True, None, "ZR"),
        (False, False, None, "EX"),
        (False, False, "OS", "OS"),
        (False, True, "EX", "EX"),
        # a code the flag contradicts gives way to the flag
        (False, True, "SR", "ZR"),
        (True, False, "ZR", "SR"),
    ],
)
def test_the_code_always_agrees_with_the_flag(taxable, abroad, given, code):
    assert vat_codes.code_for(taxable, abroad, given) == code


# --- invoices ----------------------------------------------------------------


def test_an_export_of_services_is_zero_rated_and_carries_no_vat(client, uae):
    london = _customer(client, "Thames Analytics Ltd", "GB")
    inv = _invoice(
        client,
        london,
        [
            {
                "description": "Advisory, November",
                "quantity": 10,
                "rate": 1500,
                "vat_code": "ZR",
            }
        ],
    )
    assert Decimal(inv["tax_amount"]) == 0
    assert Decimal(inv["total"]) == Decimal("15000")
    assert inv["lines"][0]["vat_code"] == "ZR"
    assert _codes(uae, inv["id"]) == [("ZR", False)]


def test_vat_falls_only_on_the_standard_rated_lines(client, uae):
    local = _customer(client, "Desert Rose Trading LLC")
    inv = _invoice(
        client,
        local,
        [
            {
                "description": "Consulting",
                "quantity": 1,
                "rate": 1000,
                "vat_code": "SR",
            },
            {
                "description": "Residential rent",
                "quantity": 1,
                "rate": 2000,
                "vat_code": "EX",
            },
            {
                "description": "Visa fee passed on",
                "quantity": 1,
                "rate": 300,
                "vat_code": "OS",
            },
        ],
    )
    assert Decimal(inv["tax_amount"]) == Decimal("50.00")
    assert Decimal(inv["total"]) == Decimal("3350.00")
    assert _codes(uae, inv["id"]) == [("SR", True), ("EX", False), ("OS", False)]


@pytest.mark.parametrize(
    "bill_country,taxable,code",
    [(None, True, "SR"), ("AE", False, "EX"), ("DE", False, "ZR"), ("US", True, "SR")],
)
def test_a_line_sent_without_a_code_takes_its_flag_s_and_customer_s(
    client, uae, bill_country, taxable, code
):
    customer = _customer(client, f"Customer {bill_country}", bill_country)
    inv = _invoice(
        client,
        customer,
        [{"description": "Work", "quantity": 1, "rate": 100, "is_taxable": taxable}],
    )
    assert _codes(uae, inv["id"]) == [(code, taxable)]


def test_a_non_taxable_customer_s_line_is_never_standard_rated(client, uae):
    exempt = _customer(client, "Designated Zone Co", is_taxable=False)
    inv = _invoice(
        client,
        exempt,
        [{"description": "Goods", "quantity": 1, "rate": 100, "vat_code": "SR"}],
    )
    assert Decimal(inv["tax_amount"]) == 0
    ((code, flag),) = _codes(uae, inv["id"])
    assert flag is False and code != "SR"


def test_an_edit_keeps_code_and_money_together(client, uae):
    london = _customer(client, "Thames Analytics Ltd", "GB")
    inv = _invoice(
        client,
        london,
        [{"description": "A", "quantity": 1, "rate": 100, "vat_code": "ZR"}],
    )
    r = client.put(
        f"/api/invoices/{inv['id']}",
        json={
            "lines": [
                {"description": "A", "quantity": 1, "rate": 100, "vat_code": "SR"}
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert Decimal(r.json()["tax_amount"]) == Decimal("5.00")
    assert _codes(uae, inv["id"]) == [("SR", True)]


def test_a_duplicate_keeps_each_line_s_code(client, uae):
    london = _customer(client, "Thames Analytics Ltd", "GB")
    inv = _invoice(
        client,
        london,
        [{"description": "A", "quantity": 1, "rate": 100, "vat_code": "OS"}],
    )
    r = client.post(f"/api/invoices/{inv['id']}/duplicate")
    assert r.status_code == 201, r.text
    assert _codes(uae, r.json()["id"]) == [("OS", False)]


def test_a_code_that_is_not_one_is_refused(client, uae):
    customer = _customer(client, "Somebody")
    r = client.post(
        "/api/invoices",
        json={
            "customer_id": customer,
            "date": "2026-11-30",
            "lines": [{"description": "A", "quantity": 1, "rate": 1, "vat_code": "XX"}],
        },
    )
    assert r.status_code == 422


def test_a_us_company_s_lines_carry_no_code(client, db_session, seed_accounts):
    customer = _customer(client, "Local Co")
    inv = _invoice(client, customer, [{"description": "A", "quantity": 1, "rate": 100}])
    assert _codes(db_session, inv["id"]) == [(None, True)]


def test_a_sales_receipt_takes_codes_too(client, uae):
    london = _customer(client, "Thames Analytics Ltd", "GB")
    r = client.post(
        "/api/sales-receipts",
        json={
            "customer_id": london,
            "date": "2026-11-30",
            "lines": [
                {
                    "description": "Workshop",
                    "quantity": 1,
                    "rate": 800,
                    "vat_code": "ZR",
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    receipt = r.json()["invoice"]
    assert Decimal(receipt["tax_amount"]) == 0
    assert _codes(uae, receipt["id"]) == [("ZR", False)]


# --- credit memos ------------------------------------------------------------


def test_a_credit_memo_keeps_each_line_s_code(client, uae):
    local = _customer(client, "Desert Rose Trading LLC")
    r = client.post(
        "/api/credit-memos",
        json={
            "customer_id": local,
            "date": "2026-11-30",
            "lines": [
                {
                    "description": "Refund, consulting",
                    "quantity": 1,
                    "rate": 100,
                    "vat_code": "SR",
                },
                {
                    "description": "Refund, rent",
                    "quantity": 1,
                    "rate": 200,
                    "vat_code": "EX",
                },
            ],
        },
    )
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["tax_amount"]) == Decimal("5.00")
    uae.expire_all()
    cm = uae.get(CreditMemo, r.json()["id"])
    assert sorted(ln.vat_code for ln in cm.lines) == ["EX", "SR"]


# --- the tax invoice ---------------------------------------------------------


@pytest.fixture
def no_weasyprint(monkeypatch):
    monkeypatch.setattr(pdf_service, "render_pdf", lambda html, **kw: html.encode())


def test_a_usd_export_invoice_says_its_vat_in_aed_and_why_it_is_nil(
    client, uae, no_weasyprint
):
    london = _customer(client, "Thames Analytics Ltd", "GB")
    inv = _invoice(
        client,
        london,
        [
            {
                "description": "Advisory, November",
                "quantity": 10,
                "rate": 1500,
                "vat_code": "ZR",
            }
        ],
        currency="USD",
        exchange_rate="3.6725",
    )
    html = pdf_service.render_invoice_html(
        uae.get(Invoice, inv["id"]), get_all_settings(uae)
    )
    assert "TAX INVOICE" in html
    assert "(VAT 0%)" in html
    assert "USD 15,000.00" in html
    assert "VAT in AED" in html and "AED 0.00" in html
    assert "Total in AED" in html and "AED 55,087.50" in html
    assert "1 USD = 3.6725 AED" in html
    assert "Zero-rated supply" in html


def test_a_mixed_invoice_summarizes_its_supplies(client, uae, no_weasyprint):
    local = _customer(client, "Desert Rose Trading LLC")
    inv = _invoice(
        client,
        local,
        [
            {
                "description": "Consulting",
                "quantity": 1,
                "rate": 1000,
                "vat_code": "SR",
            },
            {"description": "Rent", "quantity": 1, "rate": 2000, "vat_code": "EX"},
        ],
    )
    html = pdf_service.render_invoice_html(
        uae.get(Invoice, inv["id"]), get_all_settings(uae)
    )
    assert "(VAT 5%)" in html and "(VAT exempt)" in html
    assert "Standard rated (5%)" in html and "Exempt" in html
    assert "Exempt supply" in html
    assert "VAT in AED" not in html  # an AED invoice needs no second figure


def test_a_us_invoice_prints_no_vat(client, db_session, seed_accounts, no_weasyprint):
    customer = _customer(client, "Local Co")
    inv = _invoice(client, customer, [{"description": "A", "quantity": 1, "rate": 100}])
    html = pdf_service.render_invoice_html(
        db_session.get(Invoice, inv["id"]), get_all_settings(db_session)
    )
    assert "VAT" not in html


# --- the migration -----------------------------------------------------------


def test_the_migration_adds_the_column_and_walks_back(tmp_path):
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    db = tmp_path / "vat.db"
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.attributes["database_url"] = "sqlite:///" + db.as_posix()
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["d2ae01a5c0de"]
    assert script.get_revision("d2ae01a5c0de").down_revision == "c1128e5a7d0f"
    command.upgrade(cfg, "c1128e5a7d0f")
    command.upgrade(cfg, "d2ae01a5c0de")  # its own step (#770)

    def cols(table):
        with sqlite3.connect(db) as conn:
            return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}

    assert "vat_code" in cols("invoice_lines") and "vat_code" in cols(
        "credit_memo_lines"
    )
    command.downgrade(cfg, "c1128e5a7d0f")
    assert "vat_code" not in cols("invoice_lines")
    assert "vat_code" not in cols("credit_memo_lines")
