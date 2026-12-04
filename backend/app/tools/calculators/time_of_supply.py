from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def _parse_iso(d: str | None) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(d.strip())
    except ValueError:
        return None


def evaluate_time_of_supply(
    supply_type: str,
    event_date: str | None = None,  # removal date (goods) | completion date (services) | goods receipt (RCM goods)
    invoice_date: str | None = None,
    advance_payment_date: str | None = None,
    balance_payment_date: str | None = None,
    advance_amount: float | None = None,
    balance_amount: float | None = None,
    is_composition: bool = False,
    reverse_charge: bool = False,
    service_invoice_window_days: int = 30,
) -> dict[str, Any]:
    """Deterministically resolves Time of Supply & invoice deadline under Sections 12, 13, 31 & Notif 66/2017."""
    stype = (supply_type or "").strip().lower()
    if stype not in ("goods", "services"):
        return {"status": "INSUFFICIENT_INPUTS", "calculator": "time_of_supply", "missing_fields": ["supply_type"]}

    ev_dt = _parse_iso(event_date)
    inv_dt = _parse_iso(invoice_date)
    adv_dt = _parse_iso(advance_payment_date)
    bal_dt = _parse_iso(balance_payment_date)

    # Reverse charge branch
    if reverse_charge:
        if inv_dt is None:
            return {
                "status": "INSUFFICIENT_INPUTS",
                "calculator": "time_of_supply",
                "missing_fields": ["supplier_invoice_date"],
            }
        limit_days = 30 if stype == "goods" else 60
        day_after_limit = inv_dt + timedelta(days=limit_days + 1)
        candidates = [d for d in (ev_dt if stype == "goods" else None, bal_dt or adv_dt, day_after_limit) if d is not None]
        tos_dt = min(candidates)
        sec_ref = "Section 12(3) CGST Act (30-day RCM)" if stype == "goods" else "Section 13(3) CGST Act (60-day RCM)"
        return {
            "status": "OK",
            "calculator": "time_of_supply",
            "statutory_basis": sec_ref,
            "inputs_used": {
                "supply_type": stype,
                "reverse_charge": True,
                "invoice_date": inv_dt.isoformat(),
                "payment_date": (bal_dt or adv_dt).isoformat() if (bal_dt or adv_dt) else None,
                "event_date": ev_dt.isoformat() if ev_dt else None,
            },
            "formula": f"Earliest of payment date, receipt (goods), or day after {limit_days} days from supplier invoice",
            "result": {
                "day_immediately_following_limit": day_after_limit.isoformat(),
                "time_of_supply": tos_dt.isoformat(),
            },
        }

    # Forward charge: Goods
    if stype == "goods":
        if ev_dt is None and inv_dt is None:
            return {
                "status": "INSUFFICIENT_INPUTS",
                "calculator": "time_of_supply",
                "missing_fields": ["removal_date_or_invoice_date"],
            }
        # Notification 66/2017-CT removes taxability on advances for non-composition regular goods suppliers
        invoice_due = ev_dt.isoformat() if ev_dt else None
        date_pool = [d for d in (ev_dt, inv_dt) if d is not None]
        if is_composition and adv_dt is not None:
            date_pool.append(adv_dt)
        tos_goods = min(date_pool).isoformat()
        return {
            "status": "OK",
            "calculator": "time_of_supply",
            "statutory_basis": "Section 12(2), Section 31(1)(a) CGST Act & Notification No. 66/2017-CT",
            "inputs_used": {
                "supply_type": "goods",
                "removal_date": invoice_due,
                "invoice_date": inv_dt.isoformat() if inv_dt else None,
                "advance_payment_date": adv_dt.isoformat() if adv_dt else None,
                "is_composition": is_composition,
            },
            "formula": "Regular goods: earlier of invoice date or removal due date u/s 31(1)(a); advance exempt under Notif 66/2017-CT.",
            "result": {
                "invoice_due_date_removal": invoice_due,
                "gst_on_advance_applicable": bool(is_composition),
                "time_of_supply": tos_goods,
            },
        }

    # Forward charge: Services (Section 13(2) + Rule 47 30-day check)
    if inv_dt is None and ev_dt is None:
        return {
            "status": "INSUFFICIENT_INPUTS",
            "calculator": "time_of_supply",
            "missing_fields": ["invoice_date", "completion_date"],
        }

    within_window: bool | None = None
    if inv_dt is not None and ev_dt is not None:
        within_window = (inv_dt - ev_dt).days <= service_invoice_window_days

    adv_tos = adv_dt.isoformat() if adv_dt is not None else None
    bal_candidates: list[date] = []
    if within_window is True and inv_dt is not None:
        bal_candidates.append(inv_dt)
    elif within_window is False and ev_dt is not None:
        bal_candidates.append(ev_dt)
    elif inv_dt is not None:
        bal_candidates.append(inv_dt)
    elif ev_dt is not None:
        bal_candidates.append(ev_dt)
    if bal_dt is not None:
        bal_candidates.append(bal_dt)

    bal_tos = min(bal_candidates).isoformat() if bal_candidates else None
    return {
        "status": "OK",
        "calculator": "time_of_supply",
        "statutory_basis": "Section 13(2), Section 31(2), Section 31(3)(d) CGST Act & Rules 47, 50 CGST Rules",
        "inputs_used": {
            "supply_type": "services",
            "completion_date": ev_dt.isoformat() if ev_dt else None,
            "invoice_date": inv_dt.isoformat() if inv_dt else None,
            "advance_payment_date": adv_dt.isoformat() if adv_dt else None,
            "balance_payment_date": bal_dt.isoformat() if bal_dt else None,
            "advance_amount": advance_amount,
            "balance_amount": balance_amount,
        },
        "formula": "Services: Advance taxed on receipt date (Receipt Voucher u/s 31(3)(d)/Rule 50); balance depends on 30-day Rule 47 invoice window.",
        "result": {
            "invoice_within_prescribed_period": within_window,
            "gst_on_advance_applicable": True,
            "receipt_voucher_required": adv_dt is not None,
            "advance_time_of_supply": adv_tos,
            "balance_time_of_supply": bal_tos,
        },
    }
