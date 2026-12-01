# ============================================================================
# The company's country: US (the default, what every company has always been)
# or AE, the United Arab Emirates.
#
# Chosen once, when a fresh database is seeded (SLOWBOOKS_COUNTRY on the
# Docker image, deploy/two-companies), and kept in the company_country
# setting. It is not a preference: it picks the chart of accounts, the home
# currency and the tax words, so the settings page shows it and refuses to
# change it. A US company sees exactly what it saw before this existed.
#
# For a UAE company:
#   - the tax ID is the FTA's Tax Registration Number (TRN), 15 digits, and
#     the documents call it so;
#   - the address's "state" is one of the seven emirates (the VAT return
#     splits standard-rated sales by emirate), its "ZIP" a P.O. Box;
#   - the home currency is AED, pegged to the US dollar at 3.6725.
# ============================================================================

from __future__ import annotations

import re
from decimal import Decimal

US = "US"
AE = "AE"
COUNTRIES = {US: "United States", AE: "United Arab Emirates"}

# The seven emirates, in the order the FTA's VAT 201 return lists them
# (boxes 1a to 1g). The name is what is stored and printed.
EMIRATES = (
    ("AUH", "Abu Dhabi"),
    ("DXB", "Dubai"),
    ("SHJ", "Sharjah"),
    ("AJM", "Ajman"),
    ("UAQ", "Umm Al Quwain"),
    ("RAK", "Ras Al Khaimah"),
    ("FUJ", "Fujairah"),
)
EMIRATE_NAMES = tuple(name for _, name in EMIRATES)

# The Gulf Cooperation Council. Only the UAE, Saudi Arabia, Bahrain and Oman
# charge VAT; until the GCC's shared electronic system is live, a supply to
# another GCC state is treated as one outside the UAE (an export).
GCC = {
    "AE": "United Arab Emirates",
    "SA": "Saudi Arabia",
    "BH": "Bahrain",
    "OM": "Oman",
    "KW": "Kuwait",
    "QA": "Qatar",
}
GCC_VAT_STATES = ("AE", "SA", "BH", "OM")

# The UAE dirham has been pegged to the US dollar at this rate since 1997
# (Central Bank of the UAE): 1 USD = 3.6725 AED.
AED_PER_USD = Decimal("3.6725")

UAE_VAT_RATE_PERCENT = "5"

# What a fresh UAE company's settings start as (seed_country_settings).
UAE_SETTINGS = {
    "company_country": AE,
    "home_currency": "AED",
    "default_tax_rate": UAE_VAT_RATE_PERCENT,
    "pdf_paper_size": "a4",
    "default_terms": "Net 30",
}

_TRN_SEPARATORS = re.compile(r"[\s\-\.]")
_TRN = re.compile(r"^\d{15}$")

TRN_PROBLEM = (
    "A UAE Tax Registration Number (TRN) is 15 digits, as the FTA issued it "
    "(EmaraTax shows it on the registration certificate). '{}' is not."
)


class CountryValueError(ValueError):
    """A value that is wrong for the company's country; str() is the sentence."""


def normalize_country(value) -> str:
    """'AE' / 'ae' / 'UAE' / 'United Arab Emirates' -> 'AE'; anything else
    that names the US, or nothing, -> 'US'. Unknown codes are refused."""
    text = str(value or "").strip().upper()
    if text in ("", "US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA"):
        return US
    if text in ("AE", "UAE", "ARE", "UNITED ARAB EMIRATES"):
        return AE
    raise CountryValueError(
        f"'{value}' is not a country SlowBooks keeps books for: use US or AE."
    )


def company_country(settings: dict | None) -> str:
    """The company's country from its settings: 'US' unless it says 'AE'."""
    try:
        return normalize_country((settings or {}).get("company_country"))
    except CountryValueError:
        return US


def is_uae(settings: dict | None) -> bool:
    return company_country(settings) == AE


def normalize_trn(value) -> str:
    """A TRN as the FTA writes it, 15 digits with nothing between them:
    spaces, dashes and dots people type to group it are dropped. Empty stays
    empty. Raises CountryValueError for anything that is not 15 digits."""
    text = str(value or "").strip()
    if not text:
        return ""
    digits = _TRN_SEPARATORS.sub("", text)
    if not _TRN.match(digits):
        raise CountryValueError(TRN_PROBLEM.format(text))
    return digits


def normalize_emirate(value) -> str:
    """An emirate's name as stored and printed ('Dubai'), from its name in
    any case or its three-letter code ('dxb'). Empty stays empty. Raises
    CountryValueError for anything that is not one of the seven."""
    text = " ".join(str(value or "").split())
    if not text:
        return ""
    folded = text.casefold()
    for code, name in EMIRATES:
        if folded in (code.casefold(), name.casefold()):
            return name
    raise CountryValueError(
        f"'{text}' is not an emirate. Choose one of: {', '.join(EMIRATE_NAMES)}."
    )


def clean_company_fields(country: str, fields: dict) -> list[str]:
    """Normalize, in place, the company fields its country governs: a UAE
    company's TRN (company_tax_id) and emirate (company_state). Returns the
    sentences for the values that cannot be normalized, every one at once;
    a US company's fields are left exactly as typed."""
    if country != AE:
        return []
    problems = []
    for key, normalize in (
        ("company_tax_id", normalize_trn),
        ("company_state", normalize_emirate),
    ):
        if key not in fields or fields[key] is None:
            continue
        try:
            fields[key] = normalize(fields[key])
        except CountryValueError as exc:
            problems.append(str(exc))
    return problems


def is_uae_address(country, company_settings: dict | None = None) -> bool:
    """Whether an address with this country field is in the UAE: it says so,
    or it is blank on a UAE company's books (a local customer's country is
    usually left empty)."""
    text = str(country or "").strip()
    if not text:
        return is_uae(company_settings)
    try:
        return normalize_country(text) == AE
    except CountryValueError:
        return False


# A contact's address fields: (country field, emirate field) pairs. The
# first pair's address decides whether the contact's tax_id is a UAE TRN.
CUSTOMER_ADDRESSES = (("bill_country", "bill_state"), ("ship_country", "ship_state"))
VENDOR_ADDRESSES = (("country", "state"),)


def default_contact_country(
    company_settings: dict | None, values: dict, sent: set, addresses
) -> None:
    """A new contact whose address names no country is in the company's own:
    on a UAE company's books "AE", where the schema's default says "US". Only
    a country the request did not send (``sent``, the fields it set) is
    filled; a US company's contacts keep the schema's default."""
    if not is_uae(company_settings):
        return
    for country_key, _ in addresses:
        if country_key not in sent:
            values[country_key] = AE


def clean_contact_fields(
    company_settings: dict | None, values: dict, addresses, existing=None
) -> list[str]:
    """On a UAE company's books, normalize in place a customer's or vendor's
    TRN (tax_id) and the emirate of each UAE address in ``values`` (a create's
    fields, or an update's changed ones with ``existing`` the record as it
    is). An address is in the UAE when its country says so or is blank. A
    foreign contact's fields, and every field on a US company's books, are
    left as typed. Returns a sentence per value that is not a real one."""
    if not is_uae(company_settings):
        return []

    def current(key):
        if key in values:
            return values[key]
        return getattr(existing, key, None) if existing is not None else None

    problems = []
    for index, (country_key, state_key) in enumerate(addresses):
        if not is_uae_address(current(country_key), company_settings):
            continue
        keys = [state_key] + (["tax_id"] if index == 0 else [])
        for key in keys:
            if key not in values or not values[key]:
                continue
            normalize = normalize_trn if key == "tax_id" else normalize_emirate
            try:
                values[key] = normalize(values[key])
            except CountryValueError as exc:
                problems.append(str(exc))
    return problems


def tax_id_label(settings: dict | None) -> str:
    """What the company's tax number is called on screens and documents."""
    return "TRN" if is_uae(settings) else "Tax ID / EIN"


def country_profile(settings: dict | None) -> dict:
    """What the browser needs to label and check a company's fields: sent with
    the settings so the forms never hard-code a country."""
    uae = is_uae(settings)
    return {
        "country": AE if uae else US,
        "country_name": COUNTRIES[AE if uae else US],
        "tax_id_label": tax_id_label(settings),
        "state_label": "Emirate" if uae else "State",
        "zip_label": "P.O. Box" if uae else "ZIP",
        "regions": list(EMIRATE_NAMES) if uae else [],
        "tax_word": "VAT" if uae else "Sales tax",
        "vat_rate_percent": UAE_VAT_RATE_PERCENT if uae else None,
    }
