"""A new document starts in the company's home currency, and a USD document on
AED books is never booked far from the peg.

The currency picker on every document form started at USD and did not list
AED, so a UAE company's new invoice or bill opened as a USD document at rate
1: its AED figures were right, its currency wrong, and a real USD bill left at
rate 1 was booked at a quarter of its value.
"""

import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from app.services import country
from app.services.settings_service import set_setting

ROOT = Path(__file__).resolve().parents[1]
UTILS = (ROOT / "app" / "static" / "js" / "utils.js").read_text(encoding="utf-8")


def _picker(home, selected=None, rate=None):
    """currencyFormGroupsHtml as a company with ``home`` draws it."""
    start = UTILS.index("const CURRENCIES = [")
    end = UTILS.index("// The fetched rate fills the field only")
    script = (
        "const App = { settings: { home_currency: %s } };\n" % json.dumps(home)
        + UTILS[start:end]
        + "\nprocess.stdout.write(currencyFormGroupsHtml(%s, %s));"
        % (json.dumps(selected), json.dumps(rate))
    )
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout


@pytest.fixture(autouse=True)
def _node():
    import shutil

    if not shutil.which("node"):
        pytest.skip("no node")


def test_a_uae_company_s_new_document_starts_in_aed_at_rate_1():
    html = _picker("AED")
    assert "<option selected>AED</option>" in html
    assert html.index("AED") < html.index("USD")  # the home currency first
    assert 'name="exchange_rate" type="number" step="0.00000001" value="1"' in html


def test_a_us_company_s_picker_is_as_it_was():
    html = _picker("USD")
    assert "<option selected>USD</option>" in html


def test_a_document_in_another_currency_keeps_it():
    html = _picker("AED", "USD", "3.6725")
    assert "<option selected>USD</option>" in html
    assert 'value="3.6725"' in html


# --- the server ---------------------------------------------------------------


@pytest.fixture
def uae(db_session, seed_accounts):
    for key, value in country.UAE_SETTINGS.items():
        set_setting(db_session, key, value)
    db_session.commit()
    return seed_accounts


def _bill(client, accounts, **extra):
    v = client.post(
        "/api/vendors", json={"name": "Amazon Web Services", "country": "US"}
    )
    assert v.status_code == 201, v.text
    return client.post(
        "/api/bills",
        json={
            "vendor_id": v.json()["id"],
            "date": "2026-12-01",
            "lines": [
                {
                    "account_id": accounts["6700"].id,
                    "description": "hosting",
                    "amount": 1000,
                    "vat_code": "RC",
                }
            ],
            **extra,
        },
    )


def test_a_usd_bill_at_rate_1_on_aed_books_is_refused(client, uae):
    r = _bill(client, uae, currency="USD", exchange_rate="1")
    assert r.status_code == 422
    assert "peg" in r.json()["detail"]


@pytest.mark.parametrize("rate", ["3.6725", "3.67", "3.6735"])
def test_a_bank_s_own_usd_rate_is_taken(client, uae, rate):
    r = _bill(client, uae, currency="USD", exchange_rate=rate)
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["exchange_rate"]) == Decimal(rate)


def test_no_rate_books_at_the_peg(client, uae):
    r = _bill(client, uae, currency="USD")
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["exchange_rate"]) == Decimal("3.6725")


def test_a_us_company_s_rates_are_not_judged(client, seed_accounts):
    r = _bill(client, seed_accounts, currency="EUR", exchange_rate="1")
    assert r.status_code == 201, r.text
