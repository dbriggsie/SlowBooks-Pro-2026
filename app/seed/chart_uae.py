# ============================================================================
# The chart of accounts a fresh UAE company starts with (SLOWBOOKS_COUNTRY=AE).
#
# Built from the standard chart, not beside it: the posting code finds its
# control accounts by number (app/services/control_accounts.py), so every
# number the code resolves keeps its number and type here, and only its name
# says what it is in the UAE (2200 is the VAT the company owes the FTA).
#
# What changes from the US chart:
#   - the US payroll tax liabilities (federal and state withholding, Social
#     Security, Medicare, FUTA, SUTA) are left out: UAE pay has no income tax;
#   - VAT: Output VAT on 2200, Input VAT recoverable on 1250;
#   - Corporate Tax: the 9% tax payable and its expense;
#   - end-of-service gratuity: the provision UAE labour law makes an employer
#     accrue, and its expense; employer GPSSA pension for UAE nationals;
#   - the costs every UAE company has: trade licence and government fees,
#     visas and Emirates ID, staff medical insurance (mandatory in Dubai and
#     Abu Dhabi), the security deposits a lease and utilities take;
#   - equity: share capital, and the shareholder's current account a sole
#     shareholder (SPC) funds the company through.
#
# Every account here is an ordinary one a bookkeeper may rename, and VAT on
# purchases (1250) is not yet posted by the bill forms: that is the VAT
# engine's work (docs/design/uae.md).
# ============================================================================

from app.seed.chart_of_accounts import CHART_OF_ACCOUNTS

# The US-only accounts a UAE company does not start with. None of them is a
# control account; payroll_accounts.py makes them on demand for a US pay run.
_DROP = {
    "2310",  # Federal Income Tax Payable
    "2320",  # State Income Tax Payable
    "2330",  # Social Security Payable
    "2340",  # Medicare Payable
    "2350",  # FUTA Payable
    "2360",  # State Unemployment (SUTA) Payable
    "4200",  # Material Income (construction words; the US chart's own)
    "4300",  # Labor Income
}

_RENAME = {
    "1000": "Bank - Current Account",
    "1010": "Bank - Savings / Deposit Account",
    "2200": "VAT Payable (Output VAT)",
    "2300": "Salaries Payable",
    "2370": "Other Payroll Deductions Payable",
    "2390": "Accrued Annual Leave",
    "3000": "Share Capital",
    "3100": "Dividends / Drawings",
    "6100": "Vehicle Expenses",
    "6110": "Salaries & Wages",
    "6120": "Employer Pension Contributions (GPSSA)",
    "6130": "Staff Medical Insurance",
    "6140": "Staff Expense Reimbursements",
    "6150": "Staff Benefits",
    "6160": "Annual Leave Expense",
    "6900": "Utilities (Electricity & Water)",
}

_ADD = [
    {
        "account_number": "1250",
        "name": "VAT Recoverable (Input VAT)",
        "account_type": "asset",
        "detail_type": "other_current_asset",
    },
    {
        "account_number": "1450",
        "name": "Security Deposits",
        "account_type": "asset",
        "detail_type": "other_current_asset",
    },
    {
        "account_number": "2250",
        "name": "Corporate Tax Payable",
        "account_type": "liability",
        "detail_type": "other_current_liability",
    },
    {
        "account_number": "2450",
        "name": "Provision for End of Service Benefits",
        "account_type": "liability",
        "detail_type": "long_term_liability",
    },
    {
        "account_number": "2600",
        "name": "Shareholder Current Account",
        "account_type": "liability",
        "detail_type": "other_current_liability",
    },
    {
        "account_number": "6155",
        "name": "End of Service Benefits Expense",
        "account_type": "expense",
    },
    {
        "account_number": "6170",
        "name": "Visa & Emirates ID Costs",
        "account_type": "expense",
    },
    {
        "account_number": "6350",
        "name": "Trade Licence & Government Fees",
        "account_type": "expense",
    },
    {
        "account_number": "6450",
        "name": "Professional Fees",
        "account_type": "expense",
    },
    {
        "account_number": "6970",
        "name": "Entertainment (VAT not recoverable)",
        "account_type": "expense",
    },
    {
        "account_number": "7900",
        "name": "Corporate Tax Expense",
        "account_type": "expense",
        "detail_type": "other_expense",
    },
]


def uae_chart() -> list[dict]:
    """The standard chart with the US-only accounts out, the rest named as a
    UAE company names them, and the UAE accounts in, ordered by number."""
    chart = []
    for entry in CHART_OF_ACCOUNTS:
        number = entry["account_number"]
        if number in _DROP:
            continue
        entry = dict(entry)
        if number in _RENAME:
            entry["name"] = _RENAME[number]
        chart.append(entry)
    chart.extend(dict(e) for e in _ADD)
    return sorted(chart, key=lambda e: e["account_number"])
