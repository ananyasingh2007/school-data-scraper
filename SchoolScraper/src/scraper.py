"""
scraper.py
----------
Core school data scraper.

Strategy (in priority order):
  1. Google Places API  – Text Search + Place Details for structured data.
  2. SerpAPI            – Google Search fallback when Places API quota is exhausted.
  3. BeautifulSoup      – Direct website scraping for description enrichment.

All collected records use the canonical field set defined in config.yaml.
"""

import os
import re
import time
import requests
from typing import Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from src.logger_setup import setup_logger

logger = setup_logger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _retry(func, retries: int = 3, delay: float = 2.0):
    """Call *func* up to *retries* times, sleeping *delay* seconds on failure."""
    for attempt in range(1, retries + 1):
        try:
            return func()
        except Exception as exc:
            logger.warning(f"Attempt {attempt}/{retries} failed: {exc}")
            if attempt < retries:
                time.sleep(delay)
    return None


def _clean_phone(raw: str) -> str:
    """Normalise a phone number to (XXX) XXX-XXXX format where possible."""
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return raw.strip()


def _clean_website(url: str) -> str:
    """Ensure the website URL starts with https://."""
    if not url:
        return ""
    url = url.strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    return url


def _safe_get(url: str, headers: dict, timeout: int = 30) -> Optional[requests.Response]:
    """Perform an HTTP GET and return the response or None on error."""
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return resp
    except requests.RequestException as exc:
        logger.debug(f"GET {url} failed: {exc}")
        return None


# ---------------------------------------------------------------------------
# Google Places API
# ---------------------------------------------------------------------------

class GooglePlacesScraper:
    """
    Uses Google Places Text Search + Place Details to discover schools
    and collect all required fields.
    """

    TEXTSEARCH_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
    DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

    DETAIL_FIELDS = (
        "name,formatted_address,formatted_phone_number,"
        "website,types,editorial_summary,business_status"
    )

    def __init__(self, api_key: str, rate_limit_delay: float = 1.0,
                 max_retries: int = 3, retry_delay: float = 2.0):
        self.api_key = api_key
        self.rate_limit_delay = rate_limit_delay
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def _text_search(self, query: str, page_token: Optional[str] = None) -> dict:
        params = {
            "query": query,
            "key": self.api_key,
            "type": "school",
        }
        if page_token:
            params["pagetoken"] = page_token

        def _call():
            resp = requests.get(self.TEXTSEARCH_URL, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()

        return _retry(_call, self.max_retries, self.retry_delay) or {}

    def _place_details(self, place_id: str) -> dict:
        params = {
            "place_id": place_id,
            "fields": self.DETAIL_FIELDS,
            "key": self.api_key,
        }

        def _call():
            resp = requests.get(self.DETAILS_URL, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()

        return _retry(_call, self.max_retries, self.retry_delay) or {}

    def _map_types_to_category(self, types: list) -> str:
        """Map Google Place types to a human-readable school category."""
        type_map = {
            "primary_school": "Elementary Schools",
            "secondary_school": "High Schools",
            "university": "University",
            "school": "K-12 Schools",
        }
        for t in types:
            if t in type_map:
                return type_map[t]
        return "Private Schools"

    def search_schools(self, city: str, category: str = "schools") -> list[dict]:
        """
        Search for all schools in *city* matching *category*.
        Handles pagination automatically.
        Returns a list of raw place records.
        """
        query = f"{category} in {city}"
        logger.info(f"[GooglePlaces] Searching: {query}")

        all_results = []
        page_token = None

        while True:
            data = self._text_search(query, page_token)
            status = data.get("status", "UNKNOWN")

            if status not in ("OK", "ZERO_RESULTS"):
                logger.warning(f"[GooglePlaces] Unexpected status '{status}' for query: {query}")
                break

            results = data.get("results", [])
            all_results.extend(results)
            logger.info(f"[GooglePlaces] Retrieved {len(results)} results (total so far: {len(all_results)})")

            page_token = data.get("next_page_token")
            if not page_token:
                break

            # Google requires a short wait before using next_page_token
            time.sleep(2)

        return all_results

    def get_school_details(self, place: dict, city: str, category: str) -> dict:
        """
        Fetch Place Details for a single place and build the canonical record.
        """
        place_id = place.get("place_id", "")
        details_data = self._place_details(place_id)
        result = details_data.get("result", {})

        time.sleep(self.rate_limit_delay)

        name = result.get("name") or place.get("name", "")
        address = result.get("formatted_address") or place.get("formatted_address", "")
        phone = _clean_phone(result.get("formatted_phone_number", ""))
        website = _clean_website(result.get("website", ""))
        types = result.get("types", place.get("types", []))
        editorial = result.get("editorial_summary", {})
        description = editorial.get("overview", "")

        mapped_category = self._map_types_to_category(types)
        # If caller supplied a more specific category, prefer that
        if category and category.lower() not in ("schools", "school"):
            mapped_category = category

        return {
            "School": name,
            "city": city,
            "category": mapped_category,
            "website": website,
            "description": description,
            "verification_status": "Verified" if result else "Unverified",
            "address": address,
            "phone": phone,
            "_place_id": place_id,      # internal – removed before output
            "_source": "Google Places API",
        }


# ---------------------------------------------------------------------------
# SerpAPI fallback
# ---------------------------------------------------------------------------

class SerpAPIScraper:
    """
    Falls back to SerpAPI Google Search results when the Places API
    quota is exceeded or unavailable.
    """

    SEARCH_URL = "https://serpapi.com/search"

    def __init__(self, api_key: str, max_retries: int = 3, retry_delay: float = 2.0):
        self.api_key = api_key
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def _search(self, query: str) -> dict:
        params = {
            "engine": "google",
            "q": query,
            "api_key": self.api_key,
            "num": 20,
        }

        def _call():
            resp = requests.get(self.SEARCH_URL, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()

        return _retry(_call, self.max_retries, self.retry_delay) or {}

    def search_schools(self, city: str, category: str) -> list[dict]:
        """
        Search SerpAPI for schools in *city* and return raw organic results.
        """
        query = f'{category} in {city}'
        logger.info(f"[SerpAPI] Searching: {query}")
        data = self._search(query)

        schools = []
        for item in data.get("local_results", {}).get("places", []):
            schools.append({
                "School": item.get("title", ""),
                "city": city,
                "category": category,
                "website": _clean_website(item.get("website", "")),
                "description": item.get("description", ""),
                "verification_status": "Unverified",
                "address": item.get("address", ""),
                "phone": _clean_phone(item.get("phone", "")),
                "_source": "SerpAPI",
            })

        # Also check organic results for any missing schools
        for item in data.get("organic_results", []):
            snippet = item.get("snippet", "")
            if any(kw in snippet.lower() for kw in ["school", "academy", "institute"]):
                schools.append({
                    "School": item.get("title", "").split(" - ")[0].strip(),
                    "city": city,
                    "category": category,
                    "website": _clean_website(item.get("link", "")),
                    "description": snippet,
                    "verification_status": "Unverified",
                    "address": "",
                    "phone": "",
                    "_source": "SerpAPI Organic",
                })

        logger.info(f"[SerpAPI] Found {len(schools)} results for: {query}")
        return schools


# ---------------------------------------------------------------------------
# Website description scraper
# ---------------------------------------------------------------------------

class WebsiteScraper:
    """
    Scrapes a school's own website to enrich missing fields (mainly description).
    """

    def __init__(self, timeout: int = 30, user_agent: str = ""):
        self.timeout = timeout
        self.headers = {
            "User-Agent": user_agent or (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }

    def scrape_description(self, website: str) -> str:
        """
        Attempt to extract a description from the school's website.
        Tries meta description first, then first meaningful paragraph.
        """
        if not website:
            return ""

        resp = _safe_get(website, self.headers, self.timeout)
        if not resp:
            return ""

        soup = BeautifulSoup(resp.text, "html.parser")

        # 1. Meta description
        meta = soup.find("meta", attrs={"name": "description"})
        if meta and meta.get("content", "").strip():
            return meta["content"].strip()

        # 2. og:description
        og = soup.find("meta", property="og:description")
        if og and og.get("content", "").strip():
            return og["content"].strip()

        # 3. First meaningful paragraph
        for p in soup.find_all("p"):
            text = p.get_text(strip=True)
            if len(text) > 80:
                return text[:500]

        return ""

    def scrape_phone(self, website: str) -> str:
        """Extract a phone number from the school website."""
        if not website:
            return ""

        resp = _safe_get(website, self.headers, self.timeout)
        if not resp:
            return ""

        text = resp.text
        phone_pattern = re.compile(
            r"(\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}"
        )
        match = phone_pattern.search(text)
        return _clean_phone(match.group(0)) if match else ""


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

class SchoolScraper:
    """
    Orchestrates school discovery and data collection across all locations.

    Priority:
      1. Google Places API (if key provided and valid)
      2. SerpAPI (if key provided)
      3. Website scraping for description enrichment
    """

    def __init__(self, config: dict):
        self.config = config
        self.gplaces = None
        self.serpapi = None
        self.web_scraper = WebsiteScraper(
            timeout=config.get("request", {}).get("timeout", 30),
            user_agent=config.get("request", {}).get("user_agent", ""),
        )

        gkey = config.get("google_places_api_key", "")
        if gkey and gkey != "YOUR_GOOGLE_PLACES_API_KEY":
            self.gplaces = GooglePlacesScraper(
                api_key=gkey,
                rate_limit_delay=config.get("request", {}).get("rate_limit_delay", 1.0),
                max_retries=config.get("request", {}).get("max_retries", 3),
                retry_delay=config.get("request", {}).get("retry_delay", 2.0),
            )
            logger.info("Google Places API scraper initialised.")
        else:
            logger.warning("No Google Places API key found. Using SerpAPI / web scraping.")

        skey = config.get("serp_api_key", "")
        if skey and skey != "YOUR_SERPAPI_KEY":
            self.serpapi = SerpAPIScraper(
                api_key=skey,
                max_retries=config.get("request", {}).get("max_retries", 3),
                retry_delay=config.get("request", {}).get("retry_delay", 2.0),
            )
            logger.info("SerpAPI scraper initialised.")

    def collect_for_location(self, location_row: dict) -> tuple[list[dict], list[dict]]:
        """
        Collect all school records for a single input location row.

        Args:
            location_row: A dict representing one row from the input file.
                          May be a pre-populated school row OR a bare location.

        Returns:
            (schools, errors) where each is a list of dicts.
        """
        # Detect whether the row is a bare location or already a school record
        city = location_row.get("city", "").strip()
        school_name = location_row.get("School", "").strip()
        category = location_row.get("category", "schools").strip() or "schools"

        schools = []
        errors = []

        # ---- Case A: Row already contains school info → verify & enrich ----
        if school_name:
            logger.info(f"Enriching existing record: {school_name} ({city})")
            record = self._enrich_existing(location_row)
            if record:
                schools.append(record)
            else:
                errors.append({
                    "Location Name": city,
                    "School Name": school_name,
                    "Missing Field(s)": "all",
                    "Reason": "Could not verify or enrich existing record",
                })
            return schools, errors

        # ---- Case B: Bare location → discover all schools ----
        logger.info(f"Discovering schools in: {city} (category: {category})")
        raw_records = []

        if self.gplaces:
            try:
                places = self.gplaces.search_schools(city, category)
                for place in places:
                    record = self.gplaces.get_school_details(place, city, category)
                    raw_records.append(record)
            except Exception as exc:
                logger.error(f"[GooglePlaces] Error for {city}: {exc}")

        if not raw_records and self.serpapi:
            try:
                raw_records = self.serpapi.search_schools(city, category)
            except Exception as exc:
                logger.error(f"[SerpAPI] Error for {city}: {exc}")

        if not raw_records:
            logger.warning(f"No schools found for location: {city}")
            errors.append({
                "Location Name": city,
                "School Name": "N/A",
                "Missing Field(s)": "all",
                "Reason": "No schools discovered via any source",
            })
            return schools, errors

        # Enrich and validate each record
        for rec in raw_records:
            enriched, missing = self._enrich_and_validate(rec)
            if enriched:
                schools.append(enriched)
            if missing:
                errors.append({
                    "Location Name": city,
                    "School Name": rec.get("School", ""),
                    "Missing Field(s)": ", ".join(missing),
                    "Reason": "Field(s) could not be collected from any source",
                })

        return schools, errors

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _enrich_existing(self, row: dict) -> Optional[dict]:
        """
        Take a pre-populated row and fill in any missing fields via web scraping.
        Returns a cleaned canonical record or None on total failure.
        """
        record = {
            "School": row.get("School", "").strip(),
            "city": row.get("city", "").strip(),
            "category": row.get("category", "").strip(),
            "website": _clean_website(row.get("website", "")),
            "description": row.get("description", "").strip(),
            "verification_status": row.get("verification_status", "Unverified").strip(),
            "address": row.get("address", "").strip(),
            "phone": _clean_phone(row.get("phone", "")),
        }

        # Fill missing description from website
        if not record["description"] and record["website"]:
            logger.debug(f"Scraping description from {record['website']}")
            record["description"] = self.web_scraper.scrape_description(record["website"])

        # Fill missing phone from website
        if not record["phone"] and record["website"]:
            logger.debug(f"Scraping phone from {record['website']}")
            record["phone"] = self.web_scraper.scrape_phone(record["website"])

        if not record["School"]:
            return None

        return record

    def _enrich_and_validate(self, rec: dict) -> tuple[Optional[dict], list[str]]:
        """
        Enrich a raw scraped record and return (record, missing_fields).
        """
        # Scrape website for missing fields
        website = rec.get("website", "")
        if not rec.get("description") and website:
            rec["description"] = self.web_scraper.scrape_description(website)
        if not rec.get("phone") and website:
            rec["phone"] = self.web_scraper.scrape_phone(website)

        # Build canonical output record
        record = {
            "School": rec.get("School", "").strip(),
            "city": rec.get("city", "").strip(),
            "category": rec.get("category", "").strip(),
            "website": _clean_website(rec.get("website", "")),
            "description": rec.get("description", "").strip(),
            "verification_status": rec.get("verification_status", "Unverified").strip(),
            "address": rec.get("address", "").strip(),
            "phone": _clean_phone(rec.get("phone", "")),
        }

        # Identify mandatory missing fields
        mandatory = ["School", "city", "address"]
        missing = [f for f in mandatory if not record.get(f)]

        if record.get("School"):
            return record, missing
        else:
            return None, ["School", "city", "address", "website", "phone"]
