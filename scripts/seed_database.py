"""Seed the database with Chart of Accounts.

SLOWBOOKS_COUNTRY picks the company's country on a FRESH database: "US" (the
default) or "AE" for the United Arab Emirates, which seeds the UAE chart and
starts the settings at AED, 5% VAT and A4 paper (app/services/country.py).
A database that already has accounts keeps its country: the variable is read
once, never to convert a company.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal
from app.models.accounts import Account, AccountType
from app.seed.chart_of_accounts import CHART_OF_ACCOUNTS
from app.seed.chart_uae import uae_chart
from app.seed.fixed_assets import ensure_default_asset_type
from app.services.country import (
    AE,
    UAE_SETTINGS,
    CountryValueError,
    company_country,
    normalize_country,
)
from app.services.payment_terms import ensure_seeded as ensure_payment_terms
from app.services.settings_service import get_all_settings, set_setting


def wanted_country() -> str:
    try:
        return normalize_country(os.environ.get("SLOWBOOKS_COUNTRY"))
    except CountryValueError as exc:
        raise SystemExit(f"SLOWBOOKS_COUNTRY: {exc}")


def chart_for_country(country: str) -> list[dict]:
    return uae_chart() if country == AE else list(CHART_OF_ACCOUNTS)


def seed_country_settings(db, country: str) -> None:
    """A fresh company's settings for its country. A US company's are the
    defaults, so nothing is written for it."""
    if country == AE:
        for key, value in UAE_SETTINGS.items():
            set_setting(db, key, value)


def seed():
    country = wanted_country()
    db = SessionLocal()
    try:
        # the terms list the forms offer (#664), whatever the chart holds
        ensure_payment_terms(db)
        db.commit()
        existing = db.query(Account).count()
        if existing > 0:
            print(f"Database already has {existing} accounts. Skipping seed.")
            have = company_country(get_all_settings(db))
            if have != country:
                print(
                    f"Note: SLOWBOOKS_COUNTRY is {country}, but these books are "
                    f"a {have} company and stay one. The country is chosen once, "
                    "when the database is first seeded."
                )
            return

        chart = chart_for_country(country)
        for entry in chart:
            account = Account(
                name=entry["name"],
                account_number=entry["account_number"],
                account_type=AccountType(entry["account_type"]),
                bank_kind=entry.get("bank_kind"),
                detail_type=entry.get("detail_type"),
                is_system=True,
            )
            db.add(account)

        db.flush()
        ensure_default_asset_type(db)
        seed_country_settings(db, country)
        db.commit()
        print(f"Seeded {len(chart)} accounts ({country}).")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
