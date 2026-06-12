"""
validator.py
------------
Validates collected school records before output.

Checks performed:
  1. Accuracy    – name, address, website, phone are non-empty where required.
  2. Duplicate   – no duplicate school records (by name + city).
  3. Completeness – mandatory fields are populated.
  4. URL          – website URLs are reachable (optional, skippable).
"""

import re
import requests
from typing import Optional
from src.logger_setup import setup_logger

logger = setup_logger(__name__)

MANDATORY_FIELDS = ["School", "city", "address"]
ALL_FIELDS = ["School", "city", "category", "website", "description",
              "verification_status", "address", "phone"]


# ---------------------------------------------------------------------------
# Individual field validators
# ---------------------------------------------------------------------------

def is_valid_url(url: str, timeout: int = 10) -> bool:
    """Return True if the URL responds with a 2xx or 3xx status code."""
    if not url:
        return False
    try:
        resp = requests.head(url, timeout=timeout, allow_redirects=True,
                             headers={"User-Agent": "Mozilla/5.0"})
        return resp.status_code < 400
    except requests.RequestException:
        try:
            resp = requests.get(url, timeout=timeout, allow_redirects=True,
                                headers={"User-Agent": "Mozilla/5.0"})
            return resp.status_code < 400
        except requests.RequestException:
            return False


def is_valid_phone(phone: str) -> bool:
    """Return True if *phone* looks like a plausible US phone number."""
    if not phone:
        return False
    digits = re.sub(r"\D", "", phone)
    return len(digits) in (10, 11)


def is_valid_address(address: str) -> bool:
    """
    Rudimentary address validation: must contain at least a number and a word,
    or a comma (city, state pattern).
    """
    if not address:
        return False
    has_number = bool(re.search(r"\d", address))
    has_letter = bool(re.search(r"[A-Za-z]", address))
    return has_number and has_letter


# ---------------------------------------------------------------------------
# Record-level validation
# ---------------------------------------------------------------------------

def validate_record(record: dict) -> tuple[bool, list[str]]:
    """
    Validate a single school record.

    Returns:
        (is_valid, list_of_issues)
    """
    issues = []

    # Mandatory fields present
    for field in MANDATORY_FIELDS:
        if not record.get(field, "").strip():
            issues.append(f"Missing mandatory field: '{field}'")

    # Address format
    if record.get("address") and not is_valid_address(record["address"]):
        issues.append(f"Address may be invalid: '{record['address']}'")

    # Phone format (warn only)
    if record.get("phone") and not is_valid_phone(record["phone"]):
        issues.append(f"Phone may be malformed: '{record['phone']}'")

    is_valid = len([i for i in issues if i.startswith("Missing mandatory")]) == 0
    return is_valid, issues


# ---------------------------------------------------------------------------
# Collection-level validation
# ---------------------------------------------------------------------------

def deduplicate(records: list[dict]) -> tuple[list[dict], int]:
    """
    Remove duplicate school records.
    Duplicates are identified by (School name lowercase, city lowercase).

    Returns:
        (deduplicated_list, number_removed)
    """
    seen = set()
    unique = []
    removed = 0

    for rec in records:
        key = (
            rec.get("School", "").strip().lower(),
            rec.get("city", "").strip().lower(),
        )
        if key in seen:
            logger.debug(f"Duplicate removed: {rec.get('School')} in {rec.get('city')}")
            removed += 1
        else:
            seen.add(key)
            unique.append(rec)

    if removed:
        logger.info(f"Deduplication: removed {removed} duplicate record(s).")

    return unique, removed


def validate_all(records: list[dict],
                 check_urls: bool = False) -> tuple[list[dict], list[dict]]:
    """
    Validate every record in *records*.

    Args:
        records:    List of canonical school dicts.
        check_urls: If True, perform live HTTP check on each website URL.
                    This is slow — enable only for QA passes.

    Returns:
        (valid_records, invalid_records)
        invalid_records contain an extra '_validation_issues' key.
    """
    valid = []
    invalid = []

    for rec in records:
        ok, issues = validate_record(rec)

        # Optional URL check
        if check_urls and rec.get("website"):
            if not is_valid_url(rec["website"]):
                issues.append(f"Website unreachable: {rec['website']}")

        if issues:
            logger.warning(
                f"Validation issues for '{rec.get('School', 'UNKNOWN')}': {issues}"
            )
            rec = dict(rec)
            rec["_validation_issues"] = "; ".join(issues)

        if ok:
            valid.append(rec)
        else:
            invalid.append(rec)

    logger.info(
        f"Validation complete: {len(valid)} valid, {len(invalid)} invalid records."
    )
    return valid, invalid


def missing_fields_report(record: dict) -> list[str]:
    """Return a list of field names that are empty in *record*."""
    return [f for f in ALL_FIELDS if not record.get(f, "").strip()]
