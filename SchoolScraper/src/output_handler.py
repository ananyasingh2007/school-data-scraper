"""
output_handler.py
-----------------
Writes collected school data to Excel files.

Produces:
  1. school_data_output.xlsx  – main output, one sheet named 'Schools'
                                 columns exactly match the template.
  2. missing_data_report.xlsx – separate report with Schools Not Found,
                                 Missing Information, and Processing Errors.

Column order is fixed and must not be changed (per assignment rules).
"""

import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from src.logger_setup import setup_logger

logger = setup_logger(__name__)

# Canonical column order – matches template exactly
TEMPLATE_COLUMNS = [
    "School",
    "city",
    "category",
    "website",
    "description",
    "verification_status",
    "address",
    "phone",
]

MISSING_REPORT_COLUMNS = [
    "Location Name",
    "School Name",
    "Missing Field(s)",
    "Reason",
]


# ---------------------------------------------------------------------------
# Style helpers
# ---------------------------------------------------------------------------

def _header_style() -> tuple:
    """Return (Font, PatternFill, Alignment) for header cells."""
    font = Font(bold=True, color="FFFFFF", size=11)
    fill = PatternFill(fill_type="solid", fgColor="2E4057")
    alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    return font, fill, alignment


def _thin_border() -> Border:
    side = Side(style="thin", color="CCCCCC")
    return Border(left=side, right=side, top=side, bottom=side)


def _apply_header(ws, columns: list[str]) -> None:
    """Write and style the header row."""
    font, fill, alignment = _header_style()
    border = _thin_border()
    for col_idx, col_name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col_name)
        cell.font = font
        cell.fill = fill
        cell.alignment = alignment
        cell.border = border


def _auto_column_widths(ws, columns: list[str]) -> None:
    """Set reasonable column widths based on content."""
    for col_idx, col_name in enumerate(columns, start=1):
        col_letter = get_column_letter(col_idx)
        max_len = len(col_name)
        for row in ws.iter_rows(min_row=2, min_col=col_idx, max_col=col_idx):
            for cell in row:
                if cell.value:
                    cell_len = min(len(str(cell.value)), 80)
                    max_len = max(max_len, cell_len)
        ws.column_dimensions[col_letter].width = min(max_len + 4, 60)


def _data_alignment(col_name: str) -> Alignment:
    """Choose alignment based on column type."""
    if col_name in ("description",):
        return Alignment(horizontal="left", vertical="top", wrap_text=True)
    return Alignment(horizontal="left", vertical="center", wrap_text=False)


# ---------------------------------------------------------------------------
# Main output writer
# ---------------------------------------------------------------------------

def write_main_output(records: list[dict], output_path: str) -> None:
    """
    Write valid school records to the main output Excel file.

    Args:
        records:     List of validated canonical school dicts.
        output_path: Full path to the output .xlsx file.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Schools"

    # Freeze header row
    ws.freeze_panes = "A2"

    # Header
    _apply_header(ws, TEMPLATE_COLUMNS)

    # Data rows
    border = _thin_border()
    for row_idx, record in enumerate(records, start=2):
        alt_fill = PatternFill(fill_type="solid", fgColor="F5F7FA") if row_idx % 2 == 0 else None
        for col_idx, col_name in enumerate(TEMPLATE_COLUMNS, start=1):
            value = record.get(col_name, "")
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = _data_alignment(col_name)
            cell.border = border
            if alt_fill:
                cell.fill = alt_fill

    # Row height for description column
    desc_col_idx = TEMPLATE_COLUMNS.index("description") + 1
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row,
                            min_col=desc_col_idx, max_col=desc_col_idx):
        for cell in row:
            ws.row_dimensions[cell.row].height = 60

    _auto_column_widths(ws, TEMPLATE_COLUMNS)

    wb.save(output_path)
    logger.info(f"Main output written: {output_path} ({len(records)} records)")


# ---------------------------------------------------------------------------
# Missing data report writer
# ---------------------------------------------------------------------------

def write_missing_report(
    scraper_errors: list[dict],
    invalid_records: list[dict],
    output_path: str,
) -> None:
    """
    Write the missing data report to Excel with three sheets:
      - Schools Not Found
      - Missing Information
      - Processing Errors

    Args:
        scraper_errors:  Errors raised during scraping (schools not found, etc.).
        invalid_records: Records that failed validation (missing mandatory fields).
        output_path:     Full path to the report .xlsx file.
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    wb = Workbook()

    # ---- Sheet 1: Schools Not Found ----
    ws_not_found = wb.active
    ws_not_found.title = "Schools Not Found"
    _apply_header(ws_not_found, MISSING_REPORT_COLUMNS)

    not_found = [e for e in scraper_errors if "No schools" in e.get("Reason", "")]
    _write_report_rows(ws_not_found, not_found, MISSING_REPORT_COLUMNS)

    # ---- Sheet 2: Missing Information ----
    ws_missing = wb.create_sheet("Missing Information")
    _apply_header(ws_missing, MISSING_REPORT_COLUMNS)

    missing_info = []
    for rec in invalid_records:
        missing_info.append({
            "Location Name": rec.get("city", ""),
            "School Name": rec.get("School", ""),
            "Missing Field(s)": rec.get("_validation_issues", ""),
            "Reason": "Mandatory field(s) could not be collected",
        })
    for e in scraper_errors:
        if "No schools" not in e.get("Reason", ""):
            missing_info.append(e)
    _write_report_rows(ws_missing, missing_info, MISSING_REPORT_COLUMNS)

    # ---- Sheet 3: Processing Errors ----
    ws_errors = wb.create_sheet("Processing Errors")
    _apply_header(ws_errors, MISSING_REPORT_COLUMNS)

    proc_errors = [
        e for e in scraper_errors
        if "technical" in e.get("Reason", "").lower()
        or "error" in e.get("Reason", "").lower()
    ]
    _write_report_rows(ws_errors, proc_errors, MISSING_REPORT_COLUMNS)

    wb.save(output_path)
    logger.info(f"Missing data report written: {output_path}")


def _write_report_rows(ws, rows: list[dict], columns: list[str]) -> None:
    border = _thin_border()
    for row_idx, row in enumerate(rows, start=2):
        for col_idx, col_name in enumerate(columns, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=row.get(col_name, ""))
            cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            cell.border = border
    _auto_column_widths(ws, columns)
