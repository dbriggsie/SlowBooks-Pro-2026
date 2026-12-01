"""Bank details on an invoice, by the invoice's currency
(pdf_service.bank_details_for).

A UAE company with an AED and a USD account: a USD invoice prints the USD
account's details beside the totals, an AED invoice the AED account's. A
currency with no block of its own prints the fallback the settings name,
else the home currency's. Nothing prints until a block is filled in, and a
sales receipt (already paid) prints none.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.models.contacts import Customer
from app.models.invoices import Invoice, InvoiceLine, InvoiceStatus
from app.models.settings import DEFAULT_SETTINGS
from app.services import country, pdf_service
from app.services.pdf_service import bank_details_for
from app.services.settings_service import get_all_settings, set_setting

AED_BANK = (
    "Falcon Consulting FZ-LLC SPC\nEmirates NBD\nIBAN AE07 0331 2345 6789 0123 456"
)
USD_BANK = "Falcon Consulting FZ-LLC SPC\nMashreq Bank USD account\nSWIFT BOMLAEAD"


def test_nothing_prints_until_a_block_is_filled_in():
    for code in ("aed", "usd", "eur", "gbp"):
        assert DEFAULT_SETTINGS[f"bank_details_{code}"] == ""
    assert bank_details_for(DEFAULT_SETTINGS, "USD") is None


def test_each_currency_prints_its_own_block():
    s = {
        "home_currency": "AED",
        "bank_details_aed": AED_BANK,
        "bank_details_usd": USD_BANK,
    }
    assert bank_details_for(s, "USD") == {"code": "USD", "text": USD_BANK}
    assert bank_details_for(s, "AED") == {"code": "AED", "text": AED_BANK}
    # a home-currency document often has no currency of its own
    assert bank_details_for(s, None)["code"] == "AED"


def test_another_currency_prints_the_fallback_else_the_home_block():
    s = {
        "home_currency": "AED",
        "bank_details_aed": AED_BANK,
        "bank_details_usd": USD_BANK,
    }
    assert bank_details_for(s, "EUR")["code"] == "AED"
    assert (
        bank_details_for({**s, "bank_details_fallback": "USD"}, "EUR")["code"] == "USD"
    )
    assert (
        bank_details_for({**s, "bank_details_fallback": "USD"}, "CHF")["code"] == "USD"
    )


def test_a_us_company_s_usd_block_prints_on_its_usd_invoices():
    s = {"home_currency": "USD", "bank_details_usd": "Chase, routing 021000021"}
    assert bank_details_for(s, None)["code"] == "USD"


# --- the settings -----------------------------------------------------------


def test_the_blocks_and_the_fallback_save(client):
    r = client.put(
        "/api/settings",
        json={"bank_details_usd": USD_BANK, "bank_details_fallback": "USD"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["bank_details_usd"] == USD_BANK
    assert r.json()["bank_details_fallback"] == "USD"


def test_a_fallback_that_is_not_a_block_is_refused(client):
    r = client.put("/api/settings", json={"bank_details_fallback": "JPY"})
    assert r.status_code == 422


def test_a_block_too_long_for_the_page_is_refused(client):
    r = client.put("/api/settings", json={"bank_details_aed": "\n".join(["line"] * 12)})
    assert r.status_code == 422
    assert "AED bank details" in r.json()["detail"]


# --- the invoice ------------------------------------------------------------


@pytest.fixture
def books(db_session, monkeypatch):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    set_setting(db_session, "bank_details_aed", AED_BANK)
    set_setting(db_session, "bank_details_usd", USD_BANK)
    db_session.commit()
    monkeypatch.setattr(pdf_service, "render_pdf", lambda html, **kw: html.encode())
    customer = Customer(name="Thames Analytics Ltd", bill_country="GB", is_active=True)
    db_session.add(customer)
    db_session.flush()
    return customer


def _invoice(db, customer, number, **over):
    inv = Invoice(
        invoice_number=number,
        customer_id=customer.id,
        date=date(2026, 11, 30),
        due_date=date(2026, 12, 30),
        status=InvoiceStatus.SENT,
        subtotal=Decimal("1000"),
        total=Decimal("1000"),
        amount_paid=Decimal("0"),
        balance_due=Decimal("1000"),
        lines=[InvoiceLine(description="Advisory", quantity=1, rate=1000, amount=1000)],
        **over,
    )
    db.add(inv)
    db.commit()
    return inv


def _html(db, inv):
    return pdf_service.render_invoice_html(inv, get_all_settings(db))


def test_a_usd_invoice_prints_the_usd_account(db_session, books):
    inv = _invoice(
        db_session, books, "B-1", currency="USD", exchange_rate=Decimal("3.6725")
    )
    html = _html(db_session, inv)
    assert "Bank details for payment (USD)" in html
    assert "SWIFT BOMLAEAD" in html
    assert "IBAN AE07" not in html


def test_an_aed_invoice_prints_the_aed_account(db_session, books):
    html = _html(db_session, _invoice(db_session, books, "B-2"))
    assert "Bank details for payment (AED)" in html
    assert "IBAN AE07" in html
    assert "SWIFT BOMLAEAD" not in html


def test_a_sales_receipt_prints_no_bank_details(db_session, books):
    inv = _invoice(db_session, books, "B-3", is_sales_receipt=True)
    assert "Bank details for payment" not in _html(db_session, inv)


def test_without_bank_details_the_totals_are_as_they_were(db_session, books):
    set_setting(db_session, "bank_details_aed", "")
    set_setting(db_session, "bank_details_usd", "")
    db_session.commit()
    html = _html(db_session, _invoice(db_session, books, "B-4"))
    assert "Bank details for payment" not in html
    assert '<div class="totals-with-bank">' not in html
