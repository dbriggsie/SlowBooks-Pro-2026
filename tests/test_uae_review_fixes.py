"""The findings of the independent review of the UAE VAT work, each kept fixed.

1. A write-off (and an early-payment discount) is the app's own credit note:
   never a negative exempt or zero-rated sale on the VAT return.
2. A credit note for a tax-exempt customer keeps a code that agrees with its
   tax, as the invoice side does.
3. A memorized bill keeps its lines' VAT codes, and the bills entered from it
   post them.
4. The VAT return's spreadsheet is safe to open (no formulas from names).
5. A contact made by any path, not only the forms, is in the company's
   country.
6. A purchase the app makes itself is coded, never "unclassified" forever.
7. The return's VAT is what the documents posted, to the fils.
8. A missing emirate is a warning, not documents "left off" that are on it.
9. A purchase VAT code means nothing on a US company's books.
10. Books Check knows a UAE company's 2200 also holds the reverse charge.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.accounts import Account
from app.models.contacts import Customer, Vendor
from app.models.credit_memos import CreditMemo
from app.models.transactions import Transaction, TransactionLine
from app.models.vendor_credits import VendorCredit, VendorCreditLine
from app.services import country
from app.services.settings_service import set_setting
from app.services.vat_return import vat_return

Q4 = (date(2026, 10, 1), date(2026, 12, 31))


@pytest.fixture
def uae(db_session, seed_accounts):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    set_setting(db_session, "company_state", "Abu Dhabi")
    db_session.commit()
    return seed_accounts


def _post(client, path, body, status=201):
    r = client.post(path, json=body)
    assert r.status_code == status, r.text
    return r.json()


def _box(r, n):
    return next(b for b in r["boxes"] if b["box"] == n)


def _invoice(client, customer_id, rate=1000, code="SR"):
    return _post(
        client,
        "/api/invoices",
        {
            "customer_id": customer_id,
            "date": "2026-10-15",
            "lines": [
                {"description": "Work", "quantity": 1, "rate": rate, "vat_code": code}
            ],
        },
    )


# 1 ---------------------------------------------------------------------------


def test_a_write_off_is_not_a_sale_on_the_return(client, db_session, uae):
    c = _post(client, "/api/customers", {"name": "Slow Payer LLC"})["id"]
    inv = _invoice(client, c)
    _post(client, f"/api/invoices/{inv['id']}/write-off", {"date": "2026-11-01"})
    db_session.expire_all()
    memo = db_session.query(CreditMemo).one()
    assert [ln.vat_code for ln in memo.lines] == ["OS"]
    r = vat_return(db_session, *Q4)
    assert (_box(r, "1a")["amount"], _box(r, "1a")["vat"]) == (
        Decimal("1000.00"),
        Decimal("50.00"),
    )
    assert _box(r, "5")["amount"] == 0 and _box(r, "4")["amount"] == 0
    assert _box(r, "8")["vat"] == Decimal("50.00")


# 2 ---------------------------------------------------------------------------


def test_an_exempt_customer_s_credit_note_agrees_with_its_invoice(
    client, db_session, uae
):
    c = _post(client, "/api/customers", {"name": "Exempt Body", "is_taxable": False})[
        "id"
    ]
    _invoice(client, c)
    cm = _post(
        client,
        "/api/credit-memos",
        {
            "customer_id": c,
            "date": "2026-11-01",
            "lines": [
                {"description": "Refund", "quantity": 1, "rate": 1000, "vat_code": "SR"}
            ],
        },
    )
    assert Decimal(cm["tax_amount"]) == 0
    db_session.expire_all()
    assert [ln.vat_code for ln in db_session.get(CreditMemo, cm["id"]).lines] == ["EX"]
    r = vat_return(db_session, *Q4)
    # the invoice and its refund cancel within box 5; nothing in box 1a
    assert _box(r, "1a")["amount"] == 0
    assert _box(r, "5")["amount"] == 0


# 3 ---------------------------------------------------------------------------


def test_a_memorized_bill_keeps_its_vat_codes(client, db_session, uae):
    aws = _post(
        client, "/api/vendors", {"name": "Amazon Web Services", "country": "US"}
    )["id"]
    mem = _post(
        client,
        "/api/memorized",
        {
            "kind": "bill",
            "name": "AWS monthly",
            "frequency": "monthly",
            "start_date": "2026-11-01",
            "vendor_id": aws,
            "lines": [
                {
                    "account_id": uae["6700"].id,
                    "description": "Hosting",
                    "amount": 1000,
                    "vat_code": "RC",
                }
            ],
        },
    )
    assert mem["lines"][0]["vat_code"] == "RC"
    r = client.post(f"/api/memorized/{mem['id']}/enter", json={"date": "2026-11-01"})
    assert r.status_code == 200, r.text
    db_session.expire_all()
    from app.models.bills import Bill

    bill = db_session.query(Bill).one()
    assert [ln.vat_code for ln in bill.lines] == ["RC"]
    ret = vat_return(db_session, *Q4)
    assert _box(ret, "3")["vat"] == Decimal("50.00")


# 4 ---------------------------------------------------------------------------


def test_the_vat_spreadsheet_never_carries_a_formula(client, uae):
    c = _post(client, "/api/customers", {"name": '=HYPERLINK("http://evil","x")'})["id"]
    _invoice(client, c)
    r = client.get("/api/reports/vat-201/csv?start_date=2026-10-01&end_date=2026-12-31")
    assert r.status_code == 200
    assert "=HYPERLINK" not in r.text.replace("'=HYPERLINK", "")


# 5 ---------------------------------------------------------------------------


def test_a_contact_made_by_any_path_is_in_the_company_s_country(db_session, uae):
    walk_in = Customer(name="Walk-in Customer", is_active=True)
    supplier = Vendor(name="Imported Supplier", is_active=True)
    db_session.add_all([walk_in, supplier])
    db_session.flush()
    assert walk_in.bill_country == "AE" and walk_in.ship_country == "AE"
    assert supplier.country == "AE"


def test_a_us_company_s_contacts_are_still_american(db_session, seed_accounts):
    c = Customer(name="Walk-in Customer", is_active=True)
    db_session.add(c)
    db_session.flush()
    assert c.bill_country == "US"


# 6 ---------------------------------------------------------------------------


def test_a_purchase_the_app_makes_is_coded(client, db_session, uae):
    v = _post(client, "/api/vendors", {"name": "Supplier"})["id"]
    vc = VendorCredit(
        credit_number="VC-SYS",
        vendor_id=v,
        date=date(2026, 11, 2),
        subtotal=Decimal("20"),
        tax_amount=Decimal("0"),
        total=Decimal("20"),
        balance_remaining=Decimal("20"),
        lines=[
            VendorCreditLine(
                description="Early-payment discount", quantity=1, rate=20, amount=20
            )
        ],
    )
    db_session.add(vc)
    db_session.flush()
    assert [ln.vat_code for ln in vc.lines] == ["NV"]
    assert vat_return(db_session, *Q4)["unclassified"] == []


# 7 ---------------------------------------------------------------------------


def test_the_return_s_vat_is_what_was_posted(client, db_session, uae):
    v = _post(client, "/api/vendors", {"name": "Dubai Supplier"})["id"]
    bill = _post(
        client,
        "/api/bills",
        {
            "vendor_id": v,
            "date": "2026-11-05",
            "currency": "USD",
            "exchange_rate": "3.6725",
            "lines": [
                {
                    "account_id": uae["6500"].id,
                    "description": "a",
                    "amount": 233.31,
                    "vat_code": "SR",
                },
                {
                    "account_id": uae["6950"].id,
                    "description": "b",
                    "amount": 55.55,
                    "vat_code": "BL",
                },
            ],
        },
    )
    db_session.expire_all()
    input_vat = db_session.query(Account).filter(Account.account_number == "1250").one()
    txn = (
        db_session.query(Transaction)
        .filter(Transaction.source_type == "bill", Transaction.source_id == bill["id"])
        .one()
    )
    posted = sum(
        (ln.debit or 0) - (ln.credit or 0)
        for ln in db_session.query(TransactionLine).filter(
            TransactionLine.transaction_id == txn.id,
            TransactionLine.account_id == input_vat.id,
        )
    )
    assert _box(vat_return(db_session, *Q4), "9")["vat"] == posted


# 8 ---------------------------------------------------------------------------


def test_a_missing_emirate_is_a_warning(client, db_session, uae):
    set_setting(db_session, "company_state", "")
    db_session.commit()
    c = _post(client, "/api/customers", {"name": "Al Reem Holdings LLC"})["id"]
    _invoice(client, c)
    r = vat_return(db_session, *Q4)
    assert r["unclassified"] == []
    assert r["warnings"] and "emirate" in r["warnings"][0]
    assert _box(r, "1a")["vat"] == Decimal("50.00")


# 9 ---------------------------------------------------------------------------


def test_a_us_company_ignores_purchase_vat_codes(client, db_session, seed_accounts):
    v = _post(client, "/api/vendors", {"name": "Local Supplier"})["id"]
    bill = _post(
        client,
        "/api/bills",
        {
            "vendor_id": v,
            "date": "2026-11-05",
            "tax_rate": 0.1,
            "lines": [
                {
                    "account_id": seed_accounts["6500"].id,
                    "description": "a",
                    "amount": 100,
                    "vat_code": "NV",
                },
                {
                    "account_id": seed_accounts["6400"].id,
                    "description": "b",
                    "amount": 100,
                },
            ],
        },
    )
    # the tax falls on both lines, as it always has
    assert Decimal(bill["tax_amount"]) == Decimal("20.00")
    assert [ln["vat_code"] for ln in bill["lines"]] == [None, None]


# 10 --------------------------------------------------------------------------


def test_books_check_counts_the_reverse_charge(client, db_session, uae):
    from app.services.books_check import books_check

    aws = _post(
        client, "/api/vendors", {"name": "Amazon Web Services", "country": "US"}
    )["id"]
    _post(
        client,
        "/api/bills",
        {
            "vendor_id": aws,
            "date": "2026-11-05",
            "lines": [
                {
                    "account_id": uae["6700"].id,
                    "description": "Hosting",
                    "amount": 1000,
                    "vat_code": "RC",
                }
            ],
        },
    )
    c = _post(client, "/api/customers", {"name": "Al Reem Holdings LLC"})["id"]
    _invoice(client, c)
    db_session.expire_all()
    row = next(r for r in books_check(db_session)["rows"] if r["key"] == "sales_tax")
    assert row["ok"], row["sentence"]
    assert "VAT" in row["name"]
    assert "$" not in row["sentence"]
