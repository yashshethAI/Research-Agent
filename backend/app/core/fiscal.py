from __future__ import annotations

from datetime import datetime, timedelta, timezone


def get_indian_fiscal_calendar() -> tuple[str, str, str]:
    """Returns (current_date_str, current_fy, preceding_fy) in IST (UTC+5:30)."""
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now = datetime.now(ist_tz)
    date_str = now.strftime("%d %B %Y")
    y = now.year
    if now.month >= 4:
        current_fy = f"FY {y}-{str(y + 1)[-2:]}"
        preceding_fy = f"FY {y - 1}-{str(y)[-2:]}"
    else:
        current_fy = f"FY {y - 1}-{str(y)[-2:]}"
        preceding_fy = f"FY {y - 2}-{str(y - 1)[-2:]}"
    return date_str, current_fy, preceding_fy
