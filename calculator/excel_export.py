"""
Per-session Excel export.

Every Session gets its own workbook under EXPORTS_DIR, named
`Session_YYYY-MM-DD_HH-MM-SS.xlsx` (local time of when the session was
created) — see Session.excel_filename, set once in views.start_session.

Every time the "Calculate Fee" button is pressed, `log_calculation()`
appends one row containing every input field and every output field of
that calculation. The workbook is saved immediately after each append, so
nothing is lost if the server stops.

This module is deliberately defensive: a problem writing the Excel file
(disk full, file open/locked, corrupted workbook, missing folder) must
never break the calculation itself. Every public function returns
(ok: bool, error: str | None) instead of letting exceptions bubble up to
the view.
"""
import shutil
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

# Column order = exactly what the spec asked for: every input field, then
# every output field, in the same order they appear on screen.
HEADERS = [
    "Timestamp",
    "Session ID",
    "Category of Sector",
    "Pollution Index Factor (PIF)",
    "Consent Type",
    "Consent Under (Acts)",
    "Total Capital Investment (Rs.)",
    "Total Capital Investment (Lakhs)",
    "Years Applied For",
    "Slab",
    "CF per Act",
    "Estimated CPCB/GPCB Notification Fee",
    "Existing GPCB Fee",
    "State Factor",
    "GPCB Annual Fee",
    "Fee Under Air Act",
    "Fee Under Water Act",
    "Final Calculated Fee",
]

HEADER_FILL = PatternFill(start_color="0D9488", end_color="0D9488", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)
TITLE_FONT = Font(bold=True, size=12, color="0B2B26")


def build_filename(session):
    """`Session_YYYY-MM-DD_HH-MM-SS.xlsx`, uniquified with the short id so
    two sessions created in the same second never collide."""
    local_created = timezone.localtime(session.created_at)
    stamp = local_created.strftime("%Y-%m-%d_%H-%M-%S")
    return f"Session_{stamp}_{session.short_id}.xlsx"


def workbook_path(session):
    filename = session.excel_filename or build_filename(session)
    return settings.EXPORTS_DIR / filename


def _new_workbook(session):
    """Builds a fresh workbook with a styled header row + a small info
    banner. Does not save to disk — caller does that."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Calculations"

    ws["A1"] = f"GPCB Fee Calculator — Session {session.short_id}"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))

    header_row = 2
    for col_idx, header in enumerate(HEADERS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.freeze_panes = f"A{header_row + 1}"
    for col_idx in range(1, len(HEADERS) + 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = 24

    return wb


def ensure_workbook(session):
    """Makes sure a valid workbook exists on disk for this session,
    creating (or recreating) it if it's missing or unreadable.
    Returns (ok, error_message)."""
    try:
        settings.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

        if not session.excel_filename:
            session.excel_filename = build_filename(session)
            session.save(update_fields=["excel_filename"])

        path = workbook_path(session)

        if path.exists():
            try:
                # Just verifying the file opens cleanly — don't keep it in
                # memory, log_calculation() will reopen it.
                load_workbook(path, read_only=True).close()
                return True, None
            except Exception:
                # Corrupted file: quarantine it instead of silently
                # deleting the applicant's data, then start fresh.
                backup = path.with_suffix(f".corrupted-{int(datetime.now().timestamp())}.xlsx")
                try:
                    shutil.move(str(path), str(backup))
                except OSError:
                    pass

        wb = _new_workbook(session)
        wb.save(path)
        return True, None
    except Exception as exc:  # noqa: BLE001 - never let export errors crash the app
        return False, str(exc)


def _num(value):
    """openpyxl chokes on Decimal in some code paths; normalise to float."""
    if isinstance(value, Decimal):
        return float(value)
    return value


def log_calculation(session, inputs, result):
    """Appends one row for this calculation and saves immediately.
    `inputs` is the raw payload the client posted (category, consent_type,
    acts, capital_investment, years); `result` is engine.calculate_fee()'s
    return dict. Returns (ok, error_message)."""
    ok, error = ensure_workbook(session)
    if not ok:
        return False, error

    path = workbook_path(session)
    try:
        try:
            wb = load_workbook(path)
        except Exception:
            # File went bad between ensure_workbook() and now (e.g. edited
            # externally) — recreate rather than fail the calculation.
            wb = _new_workbook(session)
        ws = wb["Calculations"] if "Calculations" in wb.sheetnames else wb.active

        acts = result.get("acts") or inputs.get("acts") or []
        acts_label = " + ".join(a.title() for a in acts) if acts else ""

        row = [
            timezone.localtime(timezone.now()).strftime("%Y-%m-%d %H:%M:%S"),
            str(session.id),
            result.get("category_label", inputs.get("category", "")),
            _num(result.get("pif")),
            result.get("consent_type", inputs.get("consent_type", "")),
            acts_label,
            _num(result.get("capital_investment")),
            round(_num(result.get("capital_investment_lakh")) or 0, 2)
            if result.get("capital_investment_lakh") is not None else None,
            result.get("years", inputs.get("years")),
            result.get("slab_label", ""),
            _num(result.get("cf_per_act")),
            _num(result.get("cpcb_notification_fee")),
            _num(result.get("existing_fee")),
            _num(result.get("state_factor")),
            _num(result.get("gpcb_annual_fee")),
            _num((result.get("fee_by_act") or {}).get("air")),
            _num((result.get("fee_by_act") or {}).get("water")),
            _num(result.get("gpcb_final_fee")),
        ]
        ws.append(row)
        wb.save(path)
        return True, None
    except Exception as exc:  # noqa: BLE001 - export failures must never break Calculate Fee
        return False, str(exc)
