"""The VAT 201 report over HTTP (app/routes/reports/vat_return.py): the
figures, the PDF and the spreadsheet, for a UAE company only; and every
report PDF's money in the home currency (reports.financial._in_home_currency).
"""

import pytest

from app.services import country
from app.services.settings_service import set_setting


@pytest.fixture
def uae(db_session, seed_accounts):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    set_setting(db_session, "company_state", "Abu Dhabi")
    db_session.commit()
    return seed_accounts


@pytest.fixture
def sale(client, uae):
    c = client.post("/api/customers", json={"name": "Al Reem Holdings LLC"})
    r = client.post(
        "/api/invoices",
        json={
            "customer_id": c.json()["id"],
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
    assert r.status_code == 201, r.text


Q4 = "start_date=2026-10-01&end_date=2026-12-31"


def test_a_us_company_is_told_it_keeps_sales_tax(client, seed_accounts):
    r = client.get(f"/api/reports/vat-201?{Q4}")
    assert r.status_code == 409
    assert "Sales Tax report" in r.json()["detail"]


def test_the_figures(client, sale):
    r = client.get(f"/api/reports/vat-201?{Q4}")
    assert r.status_code == 200, r.text
    data = r.json()
    box_1a = next(b for b in data["boxes"] if b["box"] == "1a")
    # the API answers money as JSON numbers
    assert box_1a["amount"] == 10000 and box_1a["vat"] == 500
    assert data["payable_tax"] == 500
    assert [s["box"] for s in data["summary"]] == ["12", "13", "14"]


def test_the_period_defaults_to_the_last_full_quarter(client, uae):
    data = client.get("/api/reports/vat-201").json()
    assert data["start"].endswith("-01")
    assert data["start"][5:7] in ("01", "04", "07", "10")


def test_a_period_backwards_is_refused(client, uae):
    r = client.get("/api/reports/vat-201?start_date=2026-12-31&end_date=2026-10-01")
    assert r.status_code == 422


def test_the_pdf(client, sale):
    r = client.get(f"/api/reports/vat-201/pdf?{Q4}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content[:4] == b"%PDF"


def test_the_spreadsheet_has_the_boxes_and_the_documents(client, sale):
    r = client.get(f"/api/reports/vat-201/csv?{Q4}")
    assert r.status_code == 200, r.text
    text = r.text
    assert "VAT 201" in text
    assert "1a,Standard rated supplies in Abu Dhabi,10000.00,500.00" in text
    assert "Al Reem Holdings LLC" in text


# --- every report PDF's money ------------------------------------------------


def test_report_money_prints_in_the_home_currency():
    from app.routes.reports.financial import _in_home_currency

    sections = [
        {"title": "P&L", "rows": [{"cells": ["Rent", "$1,234.50", "-$10.00", "3%"]}]}
    ]
    aed = _in_home_currency(sections, {"home_currency": "AED"})
    assert aed[0]["rows"][0]["cells"] == ["Rent", "AED 1,234.50", "-AED 10.00", "3%"]
    # a US company's sections are untouched
    assert _in_home_currency(sections, {"home_currency": "USD"}) is sections
