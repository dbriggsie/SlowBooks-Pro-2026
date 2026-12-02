# ============================================================================
# UAE VAT codes on sales lines: what kind of supply each line is.
#
#   SR  standard-rated, 5%         VAT 201 box 1 (by emirate)
#   ZR  zero-rated, 0%             box 4: exports of goods and services
#                                   (a service to a business abroad), and the
#                                   other zero-rated supplies
#   EX  exempt                     box 5: residential rent after the first
#                                   supply, bare land, local passenger
#                                   transport, some financial services
#   OS  out of scope               not on the return at all (disbursements,
#                                   a sale that is not a supply)
#
# The money is the taxable flag's, as it always was: a document's tax is its
# rate on the lines whose is_taxable is true (accounting.compute_line_totals),
# and a UAE company has one rate, 5%. The code says WHICH untaxed supply an
# untaxed line is, which the return needs and the flag cannot say. The two
# never disagree: a code sent with a line sets the flag (the line schemas),
# and a line saved without one, or with one the flag contradicts (an
# import, a recurring run, a converted estimate, a tax-exempt customer),
# takes the code its flag and its customer say (fill_line_vat_code, on every
# insert and update). A US company's lines carry no code.
# ============================================================================

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

SR, ZR, EX, OS = "SR", "ZR", "EX", "OS"

VAT_CODES = {
    SR: "Standard rated (5%)",
    ZR: "Zero-rated (0%)",
    EX: "Exempt",
    OS: "Out of scope",
}

# What a printed tax invoice says beside each line: its rate, or why none.
VAT_TAG = {SR: "VAT 5%", ZR: "VAT 0%", EX: "VAT exempt", OS: "outside the scope of VAT"}

# The sentence a tax invoice carries under its totals when it has lines of
# that kind: the reason no VAT is charged on them.
VAT_NOTES = {
    ZR: "Zero-rated supply: no VAT is charged on the lines marked 0%.",
    EX: "Exempt supply: no VAT is charged on the lines marked Exempt.",
    OS: "Outside the scope of UAE VAT: the lines marked Out of scope.",
}


class VatCodeError(ValueError):
    pass


def normalize_vat_code(value) -> str | None:
    """'sr' -> 'SR'; blank -> None; anything not a code -> VatCodeError."""
    text = str(value or "").strip().upper()
    if not text:
        return None
    if text not in VAT_CODES:
        raise VatCodeError(
            f"'{value}' is not a VAT code: use SR (standard rated), ZR "
            "(zero-rated), EX (exempt) or OS (out of scope)."
        )
    return text


def is_taxed(code: str | None) -> bool:
    """Whether the 5% applies to a line with this code."""
    return code == SR


def code_for(is_taxable, customer_abroad: bool, code: str | None = None) -> str:
    """The code a line keeps: its own when it agrees with the line's taxable
    flag; else the one the flag and the customer say. A taxed line is SR; an
    untaxed one is ZR for a customer abroad (an export) and EX for one in the
    UAE (a tax-exempt customer, an exempt item)."""
    taxed = is_taxable is not False
    if code in VAT_CODES and is_taxed(code) == taxed:
        return code
    if taxed:
        return SR
    return ZR if customer_abroad else EX


def agreeing_code(code, is_taxable, customer_country, company_settings=None):
    """The code a credit note line keeps once its tax is settled: the one
    given when it agrees with the line's tax, else the one the tax and the
    customer say (an exempt customer's "5%" line is EX in the UAE, ZR
    abroad). None when none was given: the save hook decides then."""
    if not code:
        return None
    from app.services.country import is_uae_address

    abroad = not is_uae_address(
        customer_country, company_settings or {"company_country": "AE"}
    )
    return code_for(is_taxable, abroad, code)


def summarize(lines) -> list[dict]:
    """A tax invoice's VAT summary: per code on the document, in the order
    SR, ZR, EX, OS, the amount of its lines. ``lines`` carry .vat_code and
    .amount."""
    from decimal import Decimal

    totals: dict[str, Decimal] = {}
    for line in lines:
        code = getattr(line, "vat_code", None)
        if code not in VAT_CODES:
            continue
        totals[code] = totals.get(code, Decimal("0")) + Decimal(
            str(getattr(line, "amount", 0) or 0)
        )
    return [
        {"code": code, "label": VAT_CODES[code], "amount": totals[code]}
        for code in VAT_CODES
        if code in totals
    ]


# --- the save hook -----------------------------------------------------------


def _company_is_uae(connection) -> bool:
    from app.models.settings import Settings
    from app.services.country import AE, CountryValueError, normalize_country

    value = connection.execute(
        select(Settings.__table__.c.value).where(
            Settings.__table__.c.key == "company_country"
        )
    ).scalar()
    try:
        return normalize_country(value) == AE
    except CountryValueError:
        return False


def _customer_abroad(connection, customer_id) -> bool:
    """Whether a document's customer bills from outside the UAE: a country
    that is set and is not the UAE. Blank is a local customer."""
    if customer_id is None:
        return False
    from app.models.contacts import Customer
    from app.services.country import is_uae_address

    country = connection.execute(
        select(Customer.__table__.c.bill_country).where(
            Customer.__table__.c.id == customer_id
        )
    ).scalar()
    return not is_uae_address(country, {"company_country": "AE"})


def fill_line_vat_code(connection, line, parent_table, parent_key, taxed=None):
    """Before a sales line is written: on a UAE company's books, give it the
    code its taxable flag and its document's customer say, keeping its own
    when that agrees (code_for); on a US company's, no code.

    ``parent_table``/``parent_key`` name the document the line hangs from
    (invoices / invoice_id). ``taxed`` is the line's flag when the line does
    not store one (a credit memo line: taxed when its memo carries tax)."""
    if not _company_is_uae(connection):
        line.vat_code = None
        return
    code = getattr(line, "vat_code", None)
    if taxed is None and not hasattr(type(line), "is_taxable"):
        # a line that stores no flag of its own (a credit memo's): the code
        # it was given is the only word on what it is (the route made it agree
        # with the line's tax, agreeing_code), and a memo with both taxed and
        # untaxed lines must keep each line's. One made with no code is the
        # app's own (a write-off, an early-payment discount): SR when its memo
        # carries VAT, else out of scope, never a sale of its own on the return
        if code in VAT_CODES:
            return
        doc = connection.execute(
            select(parent_table.c.tax_amount).where(
                parent_table.c.id == getattr(line, parent_key, None)
            )
        ).first()
        line.vat_code = SR if doc is not None and doc.tax_amount else OS
        return
    parent_id = getattr(line, parent_key, None)
    doc = connection.execute(
        select(parent_table.c.customer_id, parent_table.c.tax_amount).where(
            parent_table.c.id == parent_id
        )
    ).first()
    customer_id = doc.customer_id if doc is not None else None
    if taxed is None:
        flag = getattr(line, "is_taxable", None)
        if flag is None and doc is not None:
            flag = bool(doc.tax_amount and doc.tax_amount != 0)
    else:
        flag = taxed
    if code not in VAT_CODES and flag is None:
        flag = True
    line.vat_code = code_for(flag, _customer_abroad(connection, customer_id), code)


# ============================================================================
# Purchases: the VAT on a bill line, a supplier's credit note line.
#
#   SR  the supplier charged 5% and it is reclaimable: the line's cost is its
#       net amount, and its share of the bill's VAT is debited to 1250 VAT
#       Recoverable (input VAT), VAT 201 box 9
#   RC  reverse charge: a service bought from a supplier abroad, who charges
#       no UAE VAT. The buyer accounts for it: DR 1250 / CR 2200 at 5% of the
#       line, boxes 3 and 10, nil to pay for a business that may reclaim it
#   NV  no VAT: a supplier that is not registered, an exempt or zero-rated
#       purchase, something outside the scope; nothing on the return
#   BL  blocked: VAT was charged but may not be reclaimed (entertainment,
#       a car for private use); it stays in the line's cost, as US sales tax
#       on a purchase always has
#
# A US company's purchase lines carry no code and post as they always have
# (the tax spread into the cost). On a UAE company's books a line saved
# without one takes SR on a bill that carries VAT and NV on one that does
# not (resolve_purchase_code); RC is only ever chosen, never guessed.
# ============================================================================

P_SR, P_RC, P_NV, P_BL = "SR", "RC", "NV", "BL"
PURCHASE_CODES = {
    P_SR: "5% reclaimable",
    P_RC: "Reverse charge (imported service)",
    P_NV: "No VAT",
    P_BL: "5% not reclaimable",
}
INPUT_VAT_ACCOUNT = ("1250", "VAT Recoverable (Input VAT)")


def normalize_purchase_code(value) -> str | None:
    text = str(value or "").strip().upper()
    if not text:
        return None
    if text not in PURCHASE_CODES:
        raise VatCodeError(
            f"'{value}' is not a purchase VAT code: use SR (5% reclaimable), RC "
            "(reverse charge), NV (no VAT) or BL (5% not reclaimable)."
        )
    return text


def purchase_taxed(code: str | None) -> bool:
    """Whether the supplier's VAT (the bill's rate) falls on the line: SR and
    BL, and a line with no code (a US company's, as always)."""
    return code in (None, P_SR, P_BL)


def resolve_purchase_code(uae: bool, code: str | None, bill_taxed: bool):
    """The code a purchase line is posted and stored with."""
    if not uae:
        return None
    if code in PURCHASE_CODES:
        return code
    return P_SR if bill_taxed else P_NV


def reverse_charge_rate() -> "Decimal":
    from decimal import Decimal

    from app.services.country import UAE_VAT_RATE_PERCENT

    return Decimal(UAE_VAT_RATE_PERCENT) / 100


def input_vat_account_id(db) -> int:
    """1250 VAT Recoverable: found by its number (a bookkeeper may rename
    it), else by name, else made."""
    from app.models.accounts import Account, AccountType
    from app.services.accounting import ensure_account

    number, name = INPUT_VAT_ACCOUNT
    acct = (
        db.query(Account)
        .filter(
            Account.account_number == number, Account.account_type == AccountType.ASSET
        )
        .first()
    )
    if acct is None:
        acct = ensure_account(
            db, number, name, AccountType.ASSET, detail_type="other_current_asset"
        )
    return acct.id


def purchase_line_vat(db, code, amount, tax_share, sign=1):
    """How a purchase line's VAT posts: (what its own debit carries beyond
    its amount, the extra journal lines). ``sign`` is 1 for a bill (debits)
    and -1 for a supplier's credit note (the mirror, credits).

    SR: the share goes to 1250, the line carries none. RC: DR 1250 / CR 2200
    at 5% of the line. BL, and a line with no code: the share stays in the
    line, as before. NV: nothing."""
    from decimal import Decimal

    from app.services.accounting import _q, get_sales_tax_account_id

    zero = Decimal("0")
    share = Decimal(str(tax_share or 0))
    if code in (None, P_BL):
        return share, []
    if code == P_NV:
        return zero, []

    def entry(account_id, value, description):
        # a positive value is a debit on a bill; a credit note is the mirror
        signed = _q(value) * sign
        return {
            "account_id": account_id,
            "debit": signed if signed > 0 else zero,
            "credit": -signed if signed < 0 else zero,
            "description": description,
        }

    if code == P_SR:
        if share == 0:
            return zero, []
        return zero, [entry(input_vat_account_id(db), share, "Input VAT")]
    # reverse charge
    vat = _q(Decimal(str(amount or 0)) * reverse_charge_rate())
    if vat == 0:
        return zero, []
    return zero, [
        entry(input_vat_account_id(db), vat, "Input VAT, reverse charge"),
        entry(get_sales_tax_account_id(db), -vat, "Output VAT, reverse charge"),
    ]


def purchase_rate(db, lines, rate):
    """The rate a UAE bill's VAT is worked out at: the one sent, else, when a
    line carries VAT (SR or BL) and none was sent, the company's VAT rate. A
    bill from a supplier abroad (RC, NV lines) keeps nil.

    On a US company's books a purchase VAT code means nothing: one sent
    through the API is dropped here, with the taxed flag it set, so every
    line carries the bill's tax as it always has. The rate is the one sent."""
    if not any(getattr(ln, "vat_code", None) for ln in lines):
        return rate
    from app.services.country import is_uae
    from app.services.settings_service import get_all_settings

    if not is_uae(get_all_settings(db)):
        for ln in lines:
            ln.vat_code = None
            ln.is_taxable = None
        return rate
    if rate:
        return rate
    if not any(getattr(ln, "vat_code", None) in (P_SR, P_BL) for ln in lines):
        return rate
    return float(reverse_charge_rate())


def fill_purchase_line_vat_code(connection, line, parent_table, parent_key):
    """Before a purchase line is written with no code (one the app makes
    itself: an early-payment discount's credit, a retainage release): on a
    UAE company's books, SR when its document carries VAT, else NV, as
    resolve_purchase_code gives a typed line. A code it has is kept; a US
    company's lines keep none."""
    if getattr(line, "vat_code", None) is not None or not _company_is_uae(connection):
        return
    doc = connection.execute(
        select(parent_table.c.tax_amount).where(
            parent_table.c.id == getattr(line, parent_key, None)
        )
    ).first()
    line.vat_code = P_SR if doc is not None and doc.tax_amount else P_NV
