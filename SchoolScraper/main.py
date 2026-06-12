"""
main.py
-------
Entry point for Task 1 – School Data Collection.

Usage:
    python main.py                        # uses config/config.yaml defaults
    python main.py --input data/locs.csv  # custom input file
    python main.py --check-urls           # enable live URL validation (slow)
    python main.py --help                 # show all options

Pipeline:
    1. Load config
    2. Load input location list
    3. For each location → scrape schools (Google Places → SerpAPI → website)
    4. Deduplicate collected records
    5. Validate all records
    6. Write main output Excel
    7. Write missing data report Excel
"""

import os
import sys
import argparse
import time
import yaml
import pandas as pd

from src.scraper import SchoolScraper
from src.validator import deduplicate, validate_all, missing_fields_report
from src.output_handler import write_main_output, write_missing_report
from src.logger_setup import setup_logger

logger = setup_logger("main")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Task 1 – Automated School Data Scraper"
    )
    parser.add_argument(
        "--config", default="config/config.yaml",
        help="Path to config YAML file (default: config/config.yaml)"
    )
    parser.add_argument(
        "--input", default=None,
        help="Path to input CSV/Excel location file (overrides config)"
    )
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory to write output files (overrides config)"
    )
    parser.add_argument(
        "--check-urls", action="store_true",
        help="Perform live HTTP check on each school website (slow)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Load and validate input only; do not scrape"
    )
    return parser.parse_args()


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------

def load_config(config_path: str) -> dict:
    if not os.path.exists(config_path):
        logger.error(f"Config file not found: {config_path}")
        sys.exit(1)
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    logger.info(f"Config loaded from: {config_path}")
    return config


# ---------------------------------------------------------------------------
# Input loader
# ---------------------------------------------------------------------------

def load_input(input_path: str) -> list[dict]:
    """
    Load the location/school list from CSV or Excel.
    Returns a list of dicts, one per row.
    """
    if not os.path.exists(input_path):
        logger.error(f"Input file not found: {input_path}")
        sys.exit(1)

    ext = os.path.splitext(input_path)[1].lower()
    if ext in (".xlsx", ".xls"):
        df = pd.read_excel(input_path, dtype=str)
    elif ext == ".csv":
        df = pd.read_csv(input_path, dtype=str)
    else:
        logger.error(f"Unsupported input format: {ext}")
        sys.exit(1)

    df = df.fillna("")
    records = df.to_dict(orient="records")
    logger.info(f"Input loaded: {len(records)} row(s) from {input_path}")
    return records


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run(config: dict, check_urls: bool = False, dry_run: bool = False) -> None:
    input_path = config["input_file"]
    output_dir = config["output_dir"]
    logs_dir = config.get("logs_dir", "logs")

    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(logs_dir, exist_ok=True)

    # ---- Step 1: Load input ----
    location_rows = load_input(input_path)

    if dry_run:
        logger.info(f"Dry run complete. {len(location_rows)} location(s) found in input.")
        return

    # ---- Step 2: Initialise scraper ----
    scraper = SchoolScraper(config)

    # ---- Step 3: Collect schools for each location ----
    all_schools: list[dict] = []
    all_errors: list[dict] = []

    total = len(location_rows)
    for idx, row in enumerate(location_rows, start=1):
        city = row.get("city") or row.get("School") or f"Row {idx}"
        logger.info(f"Processing [{idx}/{total}]: {city}")

        try:
            schools, errors = scraper.collect_for_location(row)
            all_schools.extend(schools)
            all_errors.extend(errors)
        except Exception as exc:
            logger.error(f"Unhandled error processing '{city}': {exc}", exc_info=True)
            all_errors.append({
                "Location Name": city,
                "School Name": row.get("School", "N/A"),
                "Missing Field(s)": "all",
                "Reason": f"Processing error: {exc}",
            })

        # Rate-limit courtesy pause between locations
        rate_delay = config.get("request", {}).get("rate_limit_delay", 1.0)
        time.sleep(rate_delay)

    logger.info(f"Collection complete. {len(all_schools)} school(s) collected, "
                f"{len(all_errors)} error(s).")

    # ---- Step 4: Deduplicate ----
    unique_schools, dupes_removed = deduplicate(all_schools)
    logger.info(f"After deduplication: {len(unique_schools)} unique school(s) "
                f"({dupes_removed} duplicate(s) removed).")

    # ---- Step 5: Validate ----
    valid_records, invalid_records = validate_all(unique_schools, check_urls=check_urls)

    # Add invalid records' missing fields to errors
    for rec in invalid_records:
        all_errors.append({
            "Location Name": rec.get("city", ""),
            "School Name": rec.get("School", ""),
            "Missing Field(s)": rec.get("_validation_issues", ""),
            "Reason": "Failed validation – mandatory field(s) missing",
        })

    # ---- Step 6: Write main output ----
    main_output_path = os.path.join(output_dir, config.get("output_filename", "school_data_output.xlsx"))
    write_main_output(valid_records, main_output_path)

    # ---- Step 7: Write missing data report ----
    report_path = os.path.join(output_dir, config.get("missing_report_filename", "missing_data_report.xlsx"))
    write_missing_report(all_errors, invalid_records, report_path)

    # ---- Summary ----
    logger.info("=" * 60)
    logger.info("PIPELINE COMPLETE")
    logger.info(f"  Total locations processed : {total}")
    logger.info(f"  Total schools collected   : {len(all_schools)}")
    logger.info(f"  Duplicates removed        : {dupes_removed}")
    logger.info(f"  Valid records written     : {len(valid_records)}")
    logger.info(f"  Invalid / missing records : {len(invalid_records)}")
    logger.info(f"  Scraping errors           : {len(all_errors)}")
    logger.info(f"  Main output               : {main_output_path}")
    logger.info(f"  Missing data report       : {report_path}")
    logger.info("=" * 60)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    args = parse_args()

    config = load_config(args.config)

    # CLI overrides
    if args.input:
        config["input_file"] = args.input
    if args.output_dir:
        config["output_dir"] = args.output_dir

    run(config, check_urls=args.check_urls, dry_run=args.dry_run)
