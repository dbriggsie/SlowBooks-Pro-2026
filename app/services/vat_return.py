# ============================================================================
# The UAE VAT return (VAT 201) for a period: the figures to type into
# EmaraTax, box by box, from the documents dated in it.
#
#   1a-1g  standard-rated supplies by emirate: SR sales lines (invoices and
#          sales receipts, less credit notes), in the emirate of the
#          company's establishment (company_state)
#   2      tourist refunds: none (the scheme is a retailer's)
#   3      supplies subject to the reverse charge: RC bill lines (the VAT the
#          company accounts for on services bought abroad)
#   4      zero-rated supplies: ZR sales lines (exports)
#   5      exempt supplies: EX sales lines
#   6, 7   goods imported through UAE customs: not kept by SlowBooks; enter
#          them from the customs declarations
#   8      totals of 1 to 7
#   9      standard-rated expenses: SR bill lines (less supplier credit
#          notes) and the VAT they carry, which is reclaimed
#   10     reverse charge supplies, the VAT recovered on them: as box 3
#   11     totals of 9 and 10
#   12-14  VAT due, VAT recoverable, and the net to pay (or refund)
#
# Every figure is in AED: a document in another currency at the rate it was
# booked at, as its journal was. Every document counts except a voided one
# (a draft is posted, so it counts). An invoice line saved before the codes
# takes the one its taxable flag and customer give, as a save would. Any
# other line with no VAT code (a credit note's or a bill's from before the
# codes, whose VAT was posted into the cost) is not on the return; the
# answer lists those documents, so nothing is left out silently. Out-of-scope (OS) and no-VAT (NV) lines, and blocked VAT (BL),
# are not on the return, as the FTA's form has no place for them.
# ============================================================================

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.services.accounting import _q
from app.services.country import (
    EMIRATES,
    CountryValueError,
    is_uae_address,
    normalize_emirate,
)
from app.services.vat_codes import (
    EX,
    P_BL,
    P_RC,
    P_SR,
    SR,
    ZR,
    code_for,
    reverse_charge_rate,
)

ZERO = Decimal("0")
EMIRATE_BOX = {name: f"1{letter}" for (_, name), letter in zip(EMIRATES, "abcdefg")}

BOX_LABELS = {
    **{
        f"1{letter}": f"Standard rated supplies in {name}"
        for (_, name), letter in zip(EMIRATES, "abcdefg")
    },
    "2": "Tax refunds provided to tourists under the tax refunds for tourists scheme",
    "3": "Supplies subject to the reverse charge provisions",
    "4": "Zero rated supplies",
    "5": "Exempt supplies",
    "6": "Goods imported into the UAE",
    "7": "Adjustments to goods imported into the UAE",
    "8": "Totals",
    "9": "Standard rated expenses",
    "10": "Supplies subject to the reverse charge provisions",
    "11": "Totals",
    "12": "Total value of due tax for the period",
    "13": "Total value of recoverable tax for the period",
    "14": "Payable tax for the period",
}


def _aed(value, rate) -> Decimal:
    return Decimal(str(value or 0)) * Decimal(str(rate or 1))


def _status(doc) -> str:
    s = getattr(doc, "status", None)
    return str(getattr(s, "value", s) or "")


class _Box:
    def __init__(self):
        self.amount = ZERO
        self.vat = ZERO
        self.documents: dict[tuple, dict] = {}

    def add(self, doc_key, doc_info, amount, vat=ZERO):
        self.amount += amount
        self.vat += vat
        row = self.documents.setdefault(
            doc_key, {**doc_info, "amount": ZERO, "vat": ZERO}
        )
        row["amount"] += amount
        row["vat"] += vat

    def answer(self, number):
        return {
            "box": number,
            "label": BOX_LABELS[number],
            "amount": _q(self.amount),
            "vat": _q(self.vat),
            "documents": sorted(
                (
                    {**row, "amount": _q(row["amount"]), "vat": _q(row["vat"])}
                    for row in self.documents.values()
                ),
                key=lambda r: (r["date"], r["kind"], r["number"] or ""),
            ),
        }


def _split_vat(vat_total: Decimal, bases: dict) -> dict:
    """The document's VAT over its taxed lines' kinds, in proportion; the
    last kind takes the remainder so the parts add up to the whole."""
    taxed = {k: v for k, v in bases.items() if v}
    whole = sum(taxed.values(), ZERO)
    out, given = {}, ZERO
    keys = list(taxed)
    for i, key in enumerate(keys):
        if i == len(keys) - 1:
            out[key] = vat_total - given
        else:
            out[key] = _q(vat_total * taxed[key] / whole) if whole else ZERO
            given += out[key]
    return out


def vat_return(db: Session, start: date, end: date) -> dict:
    """The VAT 201 figures for documents dated start..end, both included."""
    from app.models.bills import Bill
    from app.models.credit_memos import CreditMemo
    from app.models.invoices import Invoice
    from app.models.vendor_credits import VendorCredit
    from app.services.settings_service import get_all_settings

    settings = get_all_settings(db)
    try:
        emirate = normalize_emirate(settings.get("company_state")) or None
    except CountryValueError:
        emirate = None
    box_1 = EMIRATE_BOX.get(emirate or "", None)

    boxes = {n: _Box() for n in BOX_LABELS}
    unclassified: dict[tuple, dict] = {}

    def info(kind, doc, number, name):
        return {
            "kind": kind,
            "id": doc.id,
            "number": number,
            "date": doc.date.isoformat() if doc.date else "",
            "name": name or "",
        }

    # --- sales: invoices and sales receipts (+), credit notes (-) ----------
    sales = []
    for inv in (
        db.query(Invoice).filter(Invoice.date >= start, Invoice.date <= end).all()
    ):
        if _status(inv) == "void":
            continue
        kind = "sales_receipt" if inv.is_sales_receipt else "invoice"
        name = inv.customer.name if inv.customer else ""
        sales.append((kind, inv, inv.invoice_number, name, 1, inv.exchange_rate))
    for cm in (
        db.query(CreditMemo)
        .filter(CreditMemo.date >= start, CreditMemo.date <= end)
        .all()
    ):
        if _status(cm) == "void":
            continue
        name = cm.customer.name if cm.customer else ""
        sales.append(("credit_memo", cm, cm.memo_number, name, -1, None))

    for kind, doc, number, name, sign, rate in sales:
        key = (kind, doc.id)
        meta = info(kind, doc, number, name)
        bases = {SR: ZERO, ZR: ZERO, EX: ZERO}
        abroad = not is_uae_address(
            doc.customer.bill_country if doc.customer else None, settings
        )
        for line in doc.lines:
            code = getattr(line, "vat_code", None)
            if code is None and getattr(line, "is_taxable", None) is not None:
                # a line saved before the codes (an invoice's keeps its flag):
                # the code its flag and customer give, as the save would
                code = code_for(line.is_taxable, abroad)
            amount = sign * _aed(line.amount, rate)
            if code is None:
                if line.amount:
                    unclassified[key] = meta
                continue
            if code in bases:
                bases[code] += amount
        vat = sign * _aed(doc.tax_amount, rate)
        if key in unclassified and not bases[SR]:
            # its VAT cannot be told apart from lines nobody has classified:
            # the document is listed, and none of it is on the return
            vat = ZERO
        if bases[SR] or vat:
            target = box_1 or "1a"
            if box_1 is None:
                unclassified[key] = {**meta, "reason": "no emirate"}
            boxes[target].add(key, meta, bases[SR], vat)
        if bases[ZR]:
            boxes["4"].add(key, meta, bases[ZR])
        if bases[EX]:
            boxes["5"].add(key, meta, bases[EX])

    # --- purchases: bills (+), supplier credit notes (-) -------------------
    purchases = []
    for bill in db.query(Bill).filter(Bill.date >= start, Bill.date <= end).all():
        if _status(bill) == "void":
            continue
        name = bill.vendor.name if bill.vendor else ""
        purchases.append(("bill", bill, bill.bill_number, name, 1, bill.exchange_rate))
    for vc in (
        db.query(VendorCredit)
        .filter(VendorCredit.date >= start, VendorCredit.date <= end)
        .all()
    ):
        if _status(vc) == "void":
            continue
        name = vc.vendor.name if vc.vendor else ""
        purchases.append(
            (
                "vendor_credit",
                vc,
                vc.credit_number,
                name,
                -1,
                getattr(vc, "exchange_rate", None),
            )
        )

    rc_rate = reverse_charge_rate()
    for kind, doc, number, name, sign, rate in purchases:
        key = (kind, doc.id)
        meta = info(kind, doc, number, name)
        bases = {P_SR: ZERO, P_BL: ZERO}
        rc_base = ZERO
        rc_vat = ZERO
        for line in doc.lines:
            code = getattr(line, "vat_code", None)
            if code is None:
                if line.amount:
                    unclassified[key] = meta
                continue
            if code in bases:
                bases[code] += sign * _aed(line.amount, rate)
            elif code == P_RC:
                # the VAT as the journal posted it: 5% of the line, in AED
                line_vat = _q(Decimal(str(line.amount or 0)) * rc_rate)
                rc_base += sign * _aed(line.amount, rate)
                rc_vat += sign * _aed(line_vat, rate)
        if bases[P_SR] or bases[P_BL]:
            shares = _split_vat(sign * _aed(doc.tax_amount, rate), bases)
            if bases[P_SR]:
                boxes["9"].add(key, meta, bases[P_SR], shares.get(P_SR, ZERO))
        if rc_base:
            boxes["3"].add(key, meta, rc_base, rc_vat)
            boxes["10"].add(key, meta, rc_base, rc_vat)

    # --- totals ------------------------------------------------------------
    for n in [f"1{c}" for c in "abcdefg"] + ["2", "3", "4", "5", "6", "7"]:
        boxes["8"].amount += boxes[n].amount
        boxes["8"].vat += boxes[n].vat
    for n in ("9", "10"):
        boxes["11"].amount += boxes[n].amount
        boxes["11"].vat += boxes[n].vat
    due = _q(boxes["8"].vat)
    recoverable = _q(boxes["11"].vat)
    payable = due - recoverable

    lines = [boxes[n].answer(n) for n in BOX_LABELS if n not in ("12", "13", "14")]
    for row in lines:
        if row["box"] in ("8", "11"):
            row["documents"] = []
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "currency": "AED",
        "emirate": emirate,
        "boxes": lines,
        "due_tax": due,
        "recoverable_tax": recoverable,
        "payable_tax": payable,
        "summary": [
            {"box": "12", "label": BOX_LABELS["12"], "vat": due},
            {"box": "13", "label": BOX_LABELS["13"], "vat": recoverable},
            {"box": "14", "label": BOX_LABELS["14"], "vat": payable},
        ],
        "refund_due": payable < 0,
        "unclassified": sorted(
            unclassified.values(), key=lambda r: (r["date"], r["kind"])
        ),
        "notes": [
            "Boxes 6 and 7 (goods imported through UAE customs) are not kept in "
            "SlowBooks Pro: enter them from your customs declarations.",
        ],
    }
