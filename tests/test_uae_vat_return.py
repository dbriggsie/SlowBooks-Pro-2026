"""The VAT 201 return (app/services/vat_return.py): the figures a UAE company
types into EmaraTax, box by box, from the period's documents.

A quarter for an Abu Dhabi mainland consultancy: local work at 5%, exports to
clients abroad at 0%, a landlord's 5% rent, software bought abroad under the
reverse charge, a credit note, and a voided invoice that must not count.
"""

from datetime import date
from decimal import Decimal

import pytest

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


def _post(client, path, body):
    r = client.post(path, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _customer(client, name, bill_country=None):
    body = {"name": name}
    if bill_country:
        body["bill_country"] = bill_country
    return _post(client, "/api/customers", body)["id"]


def _vendor(client, name, vendor_country=None):
    body = {"name": name}
    if vendor_country:
        body["country"] = vendor_country
    return _post(client, "/api/vendors", body)["id"]


def _box(result, number):
    return next(b for b in result["boxes"] if b["box"] == number)


@pytest.fixture
def quarter(client, uae):
    local = _customer(client, "Al Reem Holdings LLC")
    london = _customer(client, "Thames Analytics Ltd", "GB")
    # local work at 5%: 10,000 + 500 VAT
    _post(
        client,
        "/api/invoices",
        {
            "customer_id": local,
            "date": "2026-10-15",
            "lines": [
                {
                    "description": "Advisory",
                    "quantity": 1,
                    "rate": 10000,
                    "vat_code": "SR",
                }
            ],
        },
    )
    # an export in USD: 5,000 USD = 18,362.50 AED, zero-rated
    _post(
        client,
        "/api/invoices",
        {
            "customer_id": london,
            "date": "2026-11-05",
            "currency": "USD",
            "exchange_rate": "3.6725",
            "lines": [
                {
                    "description": "Market study",
                    "quantity": 1,
                    "rate": 5000,
                    "vat_code": "ZR",
                }
            ],
        },
    )
    # a voided invoice: never on the return
    void = _post(
        client,
        "/api/invoices",
        {
            "customer_id": local,
            "date": "2026-11-20",
            "lines": [
                {"description": "Wrong", "quantity": 1, "rate": 99999, "vat_code": "SR"}
            ],
        },
    )
    assert client.post(f"/api/invoices/{void['id']}/void").status_code == 200
    # a credit note on the local work: 1,000 + 50 VAT back
    _post(
        client,
        "/api/credit-memos",
        {
            "customer_id": local,
            "date": "2026-12-01",
            "lines": [
                {
                    "description": "Discount",
                    "quantity": 1,
                    "rate": 1000,
                    "vat_code": "SR",
                }
            ],
        },
    )
    # the landlord's rent: 6,000 + 300 VAT, reclaimable
    landlord = _vendor(client, "Abu Dhabi Office Rentals LLC")
    _post(
        client,
        "/api/bills",
        {
            "vendor_id": landlord,
            "date": "2026-10-01",
            "lines": [
                {
                    "account_id": uae["6500"].id,
                    "description": "Rent Q4",
                    "amount": 6000,
                    "vat_code": "SR",
                }
            ],
        },
    )
    # software abroad, 1,000 USD under the reverse charge: 3,672.50 AED, VAT 183.63
    aws = _vendor(client, "Amazon Web Services", "US")
    _post(
        client,
        "/api/bills",
        {
            "vendor_id": aws,
            "date": "2026-11-30",
            "currency": "USD",
            "exchange_rate": "3.6725",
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
    # a client dinner: 5% charged, not reclaimable, never on the return
    _post(
        client,
        "/api/bills",
        {
            "vendor_id": landlord,
            "date": "2026-12-10",
            "bill_number": "DIN-1",
            "lines": [
                {
                    "account_id": uae["6950"].id,
                    "description": "Dinner",
                    "amount": 400,
                    "vat_code": "BL",
                }
            ],
        },
    )
    # outside the quarter: never on it
    _post(
        client,
        "/api/invoices",
        {
            "customer_id": local,
            "date": "2027-01-02",
            "lines": [
                {
                    "description": "Next year",
                    "quantity": 1,
                    "rate": 777,
                    "vat_code": "SR",
                }
            ],
        },
    )


def test_the_quarter_box_by_box(db_session, quarter):
    r = vat_return(db_session, *Q4)
    assert r["emirate"] == "Abu Dhabi"
    # 1a, Abu Dhabi: 10,000 less the 1,000 credit note; VAT 500 - 50
    assert (_box(r, "1a")["amount"], _box(r, "1a")["vat"]) == (
        Decimal("9000.00"),
        Decimal("450.00"),
    )
    assert _box(r, "1b")["amount"] == 0  # nothing in Dubai
    assert _box(r, "4")["amount"] == Decimal("18362.50")
    assert _box(r, "5")["amount"] == 0
    assert (_box(r, "3")["amount"], _box(r, "3")["vat"]) == (
        Decimal("3672.50"),
        Decimal("183.63"),
    )
    assert (_box(r, "9")["amount"], _box(r, "9")["vat"]) == (
        Decimal("6000.00"),
        Decimal("300.00"),
    )
    assert (_box(r, "10")["amount"], _box(r, "10")["vat"]) == (
        Decimal("3672.50"),
        Decimal("183.63"),
    )
    # 8: sales and reverse charge supplies; 11: expenses and reverse charge
    assert _box(r, "8")["amount"] == Decimal("9000.00") + Decimal("18362.50") + Decimal(
        "3672.50"
    )
    assert _box(r, "8")["vat"] == Decimal("633.63")
    assert _box(r, "11")["vat"] == Decimal("483.63")
    # 12 - 13 = 14: 633.63 due, 483.63 recoverable, 150.00 to pay
    assert r["due_tax"] == Decimal("633.63")
    assert r["recoverable_tax"] == Decimal("483.63")
    assert r["payable_tax"] == Decimal("150.00")
    assert r["refund_due"] is False
    assert r["unclassified"] == []


def test_each_box_names_its_documents(db_session, quarter):
    r = vat_return(db_session, *Q4)
    names = {d["name"] for d in _box(r, "1a")["documents"]}
    assert names == {"Al Reem Holdings LLC"}
    kinds = sorted(d["kind"] for d in _box(r, "1a")["documents"])
    assert kinds == ["credit_memo", "invoice"]
    assert [d["name"] for d in _box(r, "3")["documents"]] == ["Amazon Web Services"]
    # the blocked dinner is on no box
    every = [d["number"] for b in r["boxes"] for d in b["documents"]]
    assert "DIN-1" not in every


def test_more_reclaimed_than_owed_is_a_refund(client, db_session, uae):
    landlord = _vendor(client, "Abu Dhabi Office Rentals LLC")
    _post(
        client,
        "/api/bills",
        {
            "vendor_id": landlord,
            "date": "2026-10-01",
            "lines": [
                {
                    "account_id": uae["6500"].id,
                    "description": "Rent",
                    "amount": 6000,
                    "vat_code": "SR",
                }
            ],
        },
    )
    r = vat_return(db_session, *Q4)
    assert r["payable_tax"] == Decimal("-300.00")
    assert r["refund_due"] is True


def test_an_invoice_from_before_the_codes_counts_by_its_tax_flag(
    client, db_session, uae
):
    from sqlalchemy import text

    local = _customer(client, "Al Reem Holdings LLC")
    inv = _post(
        client,
        "/api/invoices",
        {
            "customer_id": local,
            "date": "2026-10-15",
            "lines": [{"description": "Old work", "quantity": 1, "rate": 100}],
        },
    )
    # saved before the codes existed: the column is empty, the flag is set
    db_session.execute(
        text("UPDATE invoice_lines SET vat_code = NULL WHERE invoice_id = :i"),
        {"i": inv["id"]},
    )
    db_session.expire_all()
    r = vat_return(db_session, *Q4)
    assert (_box(r, "1a")["amount"], _box(r, "1a")["vat"]) == (
        Decimal("100.00"),
        Decimal("5.00"),
    )
    assert r["unclassified"] == []


def test_a_document_nobody_can_classify_is_listed_and_left_off(client, db_session, uae):
    from sqlalchemy import text

    local = _customer(client, "Al Reem Holdings LLC")
    cm = _post(
        client,
        "/api/credit-memos",
        {
            "customer_id": local,
            "date": "2026-10-20",
            "lines": [
                {
                    "description": "Old credit",
                    "quantity": 1,
                    "rate": 100,
                    "vat_code": "SR",
                }
            ],
        },
    )
    # a credit note line keeps no taxable flag: with no code it cannot be told
    db_session.execute(
        text("UPDATE credit_memo_lines SET vat_code = NULL WHERE credit_memo_id = :i"),
        {"i": cm["id"]},
    )
    db_session.expire_all()
    r = vat_return(db_session, *Q4)
    assert [d["number"] for d in r["unclassified"]] == [cm["memo_number"]]
    # neither its amount nor its VAT is on the return
    assert (_box(r, "1a")["amount"], _box(r, "1a")["vat"]) == (
        Decimal("0"),
        Decimal("0"),
    )
