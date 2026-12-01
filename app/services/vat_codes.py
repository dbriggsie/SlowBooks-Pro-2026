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
    if code in VAT_CODES and taxed is None and not hasattr(type(line), "is_taxable"):
        # a line that stores no flag of its own (a credit memo's): the code
        # it was given is the only word on what it is, and a memo with both
        # taxed and untaxed lines must keep each line's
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
