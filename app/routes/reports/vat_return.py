# ============================================================================
# The UAE VAT return (VAT 201): the figures to type into EmaraTax, on screen,
# as a PDF and as a spreadsheet (app/services/vat_return.py). A UAE company's
# report only: a US company is told so.
# ============================================================================

import calendar
import io
from datetime import date

from fastapi import Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.routes.reports._router import router

NOT_UAE = (
    "The VAT return is for a UAE company's books (a company created as AE). "
    "This company keeps US sales tax: see the Sales Tax report."
)


def _period(start_date, end_date):
    """The dates asked for; either left out, the last full quarter's (the
    usual VAT period)."""
    if start_date is None or end_date is None:
        today = date.today()
        q = (today.month - 1) // 3 - 1  # the quarter before this one, 0-3
        year = today.year if q >= 0 else today.year - 1
        q %= 4
        first_month, last_month = 3 * q + 1, 3 * q + 3
        start_date = start_date or date(year, first_month, 1)
        end_date = end_date or date(
            year, last_month, calendar.monthrange(year, last_month)[1]
        )
    if start_date > end_date:
        raise HTTPException(
            status_code=422, detail="The period's start is after its end."
        )
    return start_date, end_date


def _uae_or_refuse(db: Session) -> None:
    from app.services.country import is_uae
    from app.services.settings_service import get_all_settings

    if not is_uae(get_all_settings(db)):
        raise HTTPException(status_code=409, detail=NOT_UAE)


@router.get("/vat-201")
def vat_201(
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    db: Session = Depends(get_db),
):
    """The VAT 201 figures for the period (default: the last full quarter),
    box by box in AED, each box with the documents behind it; boxes 12 to 14
    the VAT due, recoverable and payable (negative: a refund). Documents whose
    lines carry no VAT code are listed in `unclassified`."""
    from app.services.vat_return import vat_return

    _uae_or_refuse(db)
    start, end = _period(start_date, end_date)
    return vat_return(db, start, end)


def _aed(value) -> str:
    from decimal import Decimal

    amount = Decimal(str(value or 0))
    sign = "-" if amount < 0 else ""
    return f"{sign}AED {abs(amount):,.2f}"


def _sections(data: dict) -> list[dict]:
    rows = []
    for box in data["boxes"]:
        style = "grand-total" if box["box"] in ("8", "11") else None
        row = {
            "cells": [box["box"], box["label"], _aed(box["amount"]), _aed(box["vat"])]
        }
        if style:
            row["style"] = style
        rows.append(row)
    for s in data["summary"]:
        rows.append(
            {"cells": [s["box"], s["label"], "", _aed(s["vat"])], "style": "subtotal"}
        )
    notes = list(data["notes"])
    if data["refund_due"]:
        notes.append("Box 14 is negative: a refund is due from the FTA.")
    if data["unclassified"]:
        notes.append(
            f"{len(data['unclassified'])} document(s) in the period have lines "
            "with no VAT code and are not on this return: "
            + ", ".join(
                f"{d['kind'].replace('_', ' ')} {d['number']}"
                for d in data["unclassified"]
            )
            + "."
        )
    period = f"{data['start']} to {data['end']}" + (
        f" · Emirate: {data['emirate']}" if data["emirate"] else ""
    )
    return [
        {
            "title": "VAT Return (VAT 201)",
            "period": period,
            "columns": ["Box", "Description", "Amount (AED)", "VAT (AED)"],
            "text_columns": 2,
            "rows": rows,
            "note": " ".join(notes) or None,
        }
    ]


@router.get("/vat-201/pdf")
def vat_201_pdf(
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    db: Session = Depends(get_db),
):
    """The VAT 201 figures as a PDF, box by box."""
    from app.routes.reports.financial import _pdf_response

    data = vat_201(start_date, end_date, db)
    return _pdf_response(
        _sections(data), db, f"vat-201_{data['start']}_{data['end']}.pdf"
    )


@router.get("/vat-201/csv")
def vat_201_csv(
    request: Request,
    start_date: date = Query(default=None),
    end_date: date = Query(default=None),
    db: Session = Depends(get_db),
):
    """The VAT 201 figures as a spreadsheet: one row per box, then every
    document behind each box."""
    from app.routes.reports.financial import _csv_download

    data = vat_201(start_date, end_date, db)
    out = io.StringIO()
    # every text cell made safe for a spreadsheet (a name like "=HYPERLINK(...")
    from app.services.csv_export import _SafeWriter

    w = _SafeWriter(out)
    w.writerow(["VAT 201", data["start"], data["end"], data["emirate"] or ""])
    w.writerow(["Box", "Description", "Amount (AED)", "VAT (AED)"])
    for box in data["boxes"]:
        w.writerow([box["box"], box["label"], box["amount"], box["vat"]])
    for s in data["summary"]:
        w.writerow([s["box"], s["label"], "", s["vat"]])
    w.writerow([])
    w.writerow(
        ["Box", "Document", "Number", "Date", "Name", "Amount (AED)", "VAT (AED)"]
    )
    for box in data["boxes"]:
        for d in box["documents"]:
            w.writerow(
                [
                    box["box"],
                    d["kind"],
                    d["number"],
                    d["date"],
                    d["name"],
                    d["amount"],
                    d["vat"],
                ]
            )
    return _csv_download(
        out.getvalue(), f"vat-201_{data['start']}_{data['end']}.csv", request
    )
