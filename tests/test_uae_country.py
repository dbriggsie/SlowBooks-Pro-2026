"""A UAE company (app/services/country.py): chosen once, when a fresh database
is seeded with SLOWBOOKS_COUNTRY=AE, and from then on the books are kept in
AED with the UAE chart, the TRN and the emirate checked as the FTA writes
them, and documents that say TAX INVOICE and VAT.

A US company, which every existing company is, sees none of it.
"""

import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.models.accounts import Account
from app.models.contacts import Customer
from app.models.credit_memos import CreditMemo, CreditMemoLine
from app.models.invoices import Invoice, InvoiceLine, InvoiceStatus
from app.models.settings import DEFAULT_SETTINGS
from app.seed.chart_of_accounts import CHART_OF_ACCOUNTS
from app.seed.chart_uae import uae_chart
from app.services import control_accounts, country, fx_service, pdf_service
from app.services.settings_service import get_all_settings, set_setting

ROOT = Path(__file__).resolve().parents[1]
TRN = "100123456700003"


def _seed_module():
    spec = importlib.util.spec_from_file_location(
        "seed_database_under_test", ROOT / "scripts" / "seed_database.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_uae(db):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db, key, value)
    db.commit()


# --- the values -------------------------------------------------------------


def test_a_company_is_american_unless_it_says_otherwise():
    assert DEFAULT_SETTINGS["company_country"] == "US"
    assert country.company_country({}) == "US"
    assert country.company_country({"company_country": "AE"}) == "AE"
    assert country.company_country({"company_country": "nonsense"}) == "US"


@pytest.mark.parametrize("typed", ["AE", "ae", "UAE", "United Arab Emirates"])
def test_the_uae_is_named_any_usual_way(typed):
    assert country.normalize_country(typed) == "AE"


def test_an_unknown_country_is_refused():
    with pytest.raises(country.CountryValueError):
        country.normalize_country("FR")


@pytest.mark.parametrize(
    "typed", ["100123456700003", "100 1234 5670 0003", "100-1234-5670-0003"]
)
def test_a_trn_is_kept_as_its_fifteen_digits(typed):
    assert country.normalize_trn(typed) == TRN


@pytest.mark.parametrize("typed", ["12345", "1001234567000031", "10012345670000A"])
def test_a_trn_that_is_not_fifteen_digits_is_refused(typed):
    with pytest.raises(country.CountryValueError, match="15 digits"):
        country.normalize_trn(typed)


def test_an_empty_trn_stays_empty():
    assert country.normalize_trn("  ") == ""


@pytest.mark.parametrize(
    "typed,name",
    [
        ("dubai", "Dubai"),
        ("DXB", "Dubai"),
        ("abu  dhabi", "Abu Dhabi"),
        ("rak", "Ras Al Khaimah"),
    ],
)
def test_an_emirate_is_stored_by_its_name(typed, name):
    assert country.normalize_emirate(typed) == name


def test_a_place_that_is_not_an_emirate_is_refused():
    with pytest.raises(country.CountryValueError, match="not an emirate"):
        country.normalize_emirate("Riyadh")


def test_the_emirates_are_in_the_vat_returns_order():
    assert country.EMIRATE_NAMES == (
        "Abu Dhabi",
        "Dubai",
        "Sharjah",
        "Ajman",
        "Umm Al Quwain",
        "Ras Al Khaimah",
        "Fujairah",
    )


def test_a_foreign_contact_on_uae_books_is_left_as_typed():
    uae = {"company_country": "AE"}
    values = {"country": "US", "state": "WA", "tax_id": "12-3456789"}
    assert country.clean_contact_fields(uae, values, country.VENDOR_ADDRESSES) == []
    assert values == {"country": "US", "state": "WA", "tax_id": "12-3456789"}


def test_a_us_company_s_contacts_are_never_checked():
    values = {"country": "AE", "state": "Nowhere", "tax_id": "123"}
    assert country.clean_contact_fields({}, values, country.VENDOR_ADDRESSES) == []


# --- the chart --------------------------------------------------------------


def test_the_uae_chart_keeps_every_control_account_on_its_number_and_type():
    chart = {e["account_number"]: e for e in uae_chart()}
    for number in control_accounts.seeded_numbers():
        assert number in chart, number
        assert control_accounts.is_control(
            number, chart[number]["account_type"], chart[number]["name"]
        ), number


def test_the_uae_chart_has_vat_corporate_tax_and_gratuity_and_no_us_payroll_tax():
    chart = {e["account_number"]: e for e in uae_chart()}
    assert len(chart) == len(uae_chart())  # no number twice
    assert chart["2200"]["name"] == "VAT Payable (Output VAT)"
    assert chart["1250"]["name"] == "VAT Recoverable (Input VAT)"
    assert chart["2250"]["name"] == "Corporate Tax Payable"
    assert chart["2450"]["name"] == "Provision for End of Service Benefits"
    for us_only in ("2310", "2320", "2330", "2340", "2350", "2360"):
        assert us_only not in chart
    # the fixed-asset seed finds these by name
    assert chart["1500"]["name"] == "Equipment"
    assert chart["1510"]["name"] == "Accumulated Depreciation"


def test_the_us_chart_is_untouched():
    assert {e["account_number"] for e in CHART_OF_ACCOUNTS} >= {"2310", "2360"}
    assert (
        next(e for e in CHART_OF_ACCOUNTS if e["account_number"] == "2200")["name"]
        == "Sales Tax Payable"
    )


# --- seeding ----------------------------------------------------------------


def test_a_fresh_database_seeded_as_ae_is_a_uae_company(
    db_session, TestSession, monkeypatch
):
    seed = _seed_module()
    monkeypatch.setattr(seed, "SessionLocal", TestSession)
    monkeypatch.setenv("SLOWBOOKS_COUNTRY", "AE")
    seed.seed()
    db_session.expire_all()
    settings = get_all_settings(db_session)
    assert settings["company_country"] == "AE"
    assert settings["home_currency"] == "AED"
    assert settings["default_tax_rate"] == "5"
    assert settings["pdf_paper_size"] == "a4"
    vat = db_session.query(Account).filter(Account.account_number == "2200").one()
    assert vat.name == "VAT Payable (Output VAT)"
    assert db_session.query(Account).count() == len(uae_chart())
    assert control_accounts.missing(db_session) == []


def test_a_fresh_database_seeded_with_no_country_is_a_us_company(
    db_session, TestSession, monkeypatch
):
    seed = _seed_module()
    monkeypatch.setattr(seed, "SessionLocal", TestSession)
    monkeypatch.delenv("SLOWBOOKS_COUNTRY", raising=False)
    seed.seed()
    db_session.expire_all()
    settings = get_all_settings(db_session)
    assert settings["company_country"] == "US"
    assert settings["home_currency"] == "USD"
    assert db_session.query(Account).count() == len(CHART_OF_ACCOUNTS)


def test_books_that_exist_are_never_converted(
    db_session, TestSession, seed_accounts, monkeypatch, capsys
):
    seed = _seed_module()
    monkeypatch.setattr(seed, "SessionLocal", TestSession)
    monkeypatch.setenv("SLOWBOOKS_COUNTRY", "AE")
    seed.seed()
    db_session.expire_all()
    assert get_all_settings(db_session)["company_country"] == "US"
    assert "stay one" in capsys.readouterr().out


# --- the settings -----------------------------------------------------------


def test_the_settings_say_how_the_country_labels_its_fields(client, db_session):
    assert client.get("/api/settings").json()["country_profile"]["tax_id_label"] == (
        "Tax ID / EIN"
    )
    _make_uae(db_session)
    profile = client.get("/api/settings").json()["country_profile"]
    assert profile["country"] == "AE"
    assert profile["tax_id_label"] == "TRN"
    assert profile["state_label"] == "Emirate"
    assert profile["regions"][1] == "Dubai"


def test_the_country_cannot_be_changed(client, db_session):
    r = client.put("/api/settings", json={"company_country": "AE"})
    assert r.status_code == 422
    assert "cannot be changed" in r.json()["detail"]
    _make_uae(db_session)
    r = client.put("/api/settings", json={"company_country": "US"})
    assert r.status_code == 422
    # saying the country it already is changes nothing
    assert (
        client.put("/api/settings", json={"company_country": "AE"}).status_code == 200
    )


def test_a_uae_company_s_trn_and_emirate_are_stored_as_the_fta_writes_them(
    client, db_session
):
    _make_uae(db_session)
    r = client.put(
        "/api/settings",
        json={"company_tax_id": "100 1234 5670 0003", "company_state": "dxb"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["company_tax_id"] == TRN
    assert r.json()["company_state"] == "Dubai"


def test_a_wrong_trn_saves_nothing(client, db_session):
    _make_uae(db_session)
    r = client.put(
        "/api/settings", json={"company_tax_id": "12345", "company_name": "Not Saved"}
    )
    assert r.status_code == 422
    assert "15 digits" in r.json()["detail"]
    db_session.expire_all()
    assert get_all_settings(db_session)["company_name"] != "Not Saved"


def test_a_us_company_s_tax_id_is_kept_as_typed(client):
    r = client.put(
        "/api/settings", json={"company_tax_id": "12-3456789", "company_state": "WA"}
    )
    assert r.status_code == 200
    assert r.json()["company_tax_id"] == "12-3456789"
    assert r.json()["company_state"] == "WA"


# --- customers and vendors --------------------------------------------------


def test_a_uae_customer_s_trn_and_emirate_are_checked(client, db_session):
    _make_uae(db_session)
    r = client.post(
        "/api/customers",
        json={
            "name": "Gulf Trading LLC",
            "tax_id": "100-1234-5670-0003",
            "bill_state": "sharjah",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["tax_id"] == TRN
    assert r.json()["bill_state"] == "Sharjah"
    # no country sent: the company's own, not the schema's "US"
    assert r.json()["bill_country"] == "AE"
    assert r.json()["ship_country"] == "AE"
    r = client.put(f"/api/customers/{r.json()['id']}", json={"tax_id": "999"})
    assert r.status_code == 422 and "15 digits" in r.json()["detail"]


def test_a_customer_abroad_keeps_its_own_tax_id(client, db_session):
    _make_uae(db_session)
    r = client.post(
        "/api/customers",
        json={
            "name": "Seattle Inc",
            "bill_country": "US",
            "bill_state": "WA",
            "tax_id": "12-3456789",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["tax_id"] == "12-3456789"


def test_a_us_company_s_new_customer_is_still_american(client):
    r = client.post("/api/customers", json={"name": "Local Co"})
    assert r.status_code == 201
    assert r.json()["bill_country"] == "US"


def test_a_uae_vendor_s_trn_is_checked(client, db_session):
    _make_uae(db_session)
    r = client.post(
        "/api/vendors", json={"name": "DEWA", "tax_id": "1001", "state": "Dubai"}
    )
    assert r.status_code == 422 and "15 digits" in r.json()["detail"]
    r = client.post(
        "/api/vendors", json={"name": "DEWA", "tax_id": TRN, "state": "Dubai"}
    )
    assert r.status_code == 201, r.text


# --- the dirham -------------------------------------------------------------


def test_usd_and_aed_are_the_peg_with_no_network(monkeypatch):
    monkeypatch.setattr(
        fx_service, "_fetch_direct", lambda *a: pytest.fail("no feed for the peg")
    )
    assert fx_service.get_rate("USD", "AED")["rate"] == Decimal("3.6725")
    back = fx_service.get_rate("AED", "USD")
    assert back["source"] == "aed-usd-peg"
    assert abs(back["rate"] * Decimal("3.6725") - 1) < Decimal("0.0000001")


def test_another_currency_reaches_aed_through_the_dollar(monkeypatch):
    # the feed's EUR -> USD leg, then the peg: 1.10 * 3.6725
    monkeypatch.setattr(
        fx_service,
        "_fetch_direct",
        lambda f, t: (
            {"rate": Decimal("1.10"), "observation_date": "2026-11-30"}
            if (f, t) == ("EUR", "USD")
            else None
        ),
    )
    result = fx_service.get_rate("EUR", "AED")
    assert result["rate"] == Decimal("4.03975000")
    assert result["source"] == "aed-usd-peg+bankofcanada-direct"
    assert result["observation_date"] == "2026-11-30"


# --- documents --------------------------------------------------------------


@pytest.fixture
def no_weasyprint(monkeypatch):
    monkeypatch.setattr(pdf_service, "render_pdf", lambda html, **kw: html.encode())


def _customer(db, **over):
    c = Customer(name="Gulf Trading LLC", is_active=True, **over)
    db.add(c)
    db.flush()
    return c


def _invoice(db, customer, **over):
    inv = Invoice(
        invoice_number="UAE-1",
        customer_id=customer.id,
        date=date(2026, 11, 1),
        due_date=date(2026, 12, 1),
        status=InvoiceStatus.SENT,
        subtotal=Decimal("1000"),
        tax_rate=Decimal("0.05"),
        tax_amount=Decimal("50"),
        total=Decimal("1050"),
        amount_paid=Decimal("0"),
        balance_due=Decimal("1050"),
        lines=[
            InvoiceLine(description="Consulting", quantity=1, rate=1000, amount=1000)
        ],
        **over,
    )
    db.add(inv)
    db.commit()
    return inv


def test_a_registered_uae_company_issues_a_tax_invoice(db_session, no_weasyprint):
    _make_uae(db_session)
    set_setting(db_session, "company_tax_id", TRN)
    db_session.commit()
    inv = _invoice(db_session, _customer(db_session, tax_id="100987654300003"))
    html = pdf_service.render_invoice_html(inv, get_all_settings(db_session))
    assert "TAX INVOICE" in html
    assert f"TRN: {TRN}" in html
    assert "TRN: 100987654300003" in html
    assert "VAT (5" in html
    assert "AED 1,050.00" in html
    assert "$1,050.00" not in html and "$1,000.00" not in html


def test_a_uae_company_without_a_trn_issues_a_plain_invoice(db_session, no_weasyprint):
    _make_uae(db_session)
    inv = _invoice(db_session, _customer(db_session))
    html = pdf_service.render_invoice_html(inv, get_all_settings(db_session))
    assert "TAX INVOICE" not in html and "INVOICE" in html
    assert "AED 1,050.00" in html


def test_a_usd_invoice_on_aed_books_prints_dollars_by_code(db_session, no_weasyprint):
    _make_uae(db_session)
    inv = _invoice(
        db_session,
        _customer(db_session),
        currency="USD",
        exchange_rate=Decimal("3.6725"),
    )
    html = pdf_service.render_invoice_html(inv, get_all_settings(db_session))
    assert "USD 1,050.00" in html
    assert "AED 1,050.00" not in html


def test_a_us_company_s_invoice_is_unchanged(db_session, no_weasyprint):
    inv = _invoice(db_session, _customer(db_session, tax_id="12-3456789"))
    set_setting(db_session, "company_tax_id", "12-3456789")
    db_session.commit()
    html = pdf_service.render_invoice_html(inv, get_all_settings(db_session))
    assert "TAX INVOICE" not in html and "TRN" not in html
    assert "$1,050.00" in html
    assert "Tax (5" in html


def test_a_registered_uae_company_s_credit_note_is_a_tax_credit_note(
    db_session, no_weasyprint
):
    _make_uae(db_session)
    set_setting(db_session, "company_tax_id", TRN)
    db_session.commit()
    customer = _customer(db_session, tax_id="100987654300003")
    cm = CreditMemo(
        memo_number="CN-1",
        customer_id=customer.id,
        date=date(2026, 11, 2),
        subtotal=Decimal("100"),
        tax_rate=Decimal("0.05"),
        tax_amount=Decimal("5"),
        total=Decimal("105"),
        balance_remaining=Decimal("105"),
        lines=[CreditMemoLine(description="Refund", quantity=1, rate=100, amount=100)],
    )
    db_session.add(cm)
    db_session.commit()
    html = pdf_service.generate_credit_memo_pdf(
        cm, get_all_settings(db_session)
    ).decode()
    assert "TAX CREDIT NOTE" in html
    assert "TRN: 100987654300003" in html
    assert "AED 105.00" in html


def test_an_emirate_named_like_its_city_is_said_once():
    from app.services.addresses import city_line

    assert city_line("Dubai", "Dubai", "P.O. Box 12345") == "Dubai, P.O. Box 12345"
    assert city_line("Al Quoz", "Dubai", "") == "Al Quoz, Dubai"
    # a US address is never shortened
    assert city_line("New York", "New York", "10001") == "New York, New York 10001"
