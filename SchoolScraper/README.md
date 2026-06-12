# Task 1 – School Data Scraper

Automated pipeline to collect comprehensive school information for all locations in the input file, validate the data, and produce output spreadsheets matching the assignment template exactly.

---

## Project Structure

```
task1_school_scraper/
├── config/
│   └── config.yaml          # All configuration (API keys, paths, settings)
├── src/
│   ├── __init__.py
│   ├── scraper.py           # Google Places API + SerpAPI + website scraping
│   ├── validator.py         # Accuracy, duplicate, completeness validation
│   ├── output_handler.py    # Excel output writer
│   └── logger_setup.py      # Centralised logging
├── data/
│   └── locations.csv        # Input location/school list (replace with your file)
├── output/                  # Generated output files (auto-created)
├── logs/                    # Log files (auto-created)
├── main.py                  # Entry point
├── requirements.txt
└── README.md
```

---

## Setup

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/school-data-scraper.git
cd school-data-scraper
```

### 2. Create and activate a virtual environment (recommended)

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure API keys

Open `config/config.yaml` and fill in your API keys:

```yaml
google_places_api_key: "YOUR_GOOGLE_PLACES_API_KEY"
serp_api_key: "YOUR_SERPAPI_KEY"
```

- **Google Places API key**: https://console.cloud.google.com/apis/credentials  
  Enable the *Places API* in your project.
- **SerpAPI key** (optional fallback): https://serpapi.com/

You can run the scraper with only one key. If neither key is provided, only website-level enrichment runs for pre-populated rows.

### 5. Prepare your input file

Replace `data/locations.csv` with your actual location/school list.  
The file must have these columns (matching the assignment template):

| Column | Required |
|--------|----------|
| School | No (leave blank to trigger discovery mode) |
| city | Yes |
| category | No |
| website | No |
| description | No |
| verification_status | No |
| address | No |
| phone | No |

Excel (`.xlsx`) files are also supported.

---

## Execution

### Basic run (uses config defaults)

```bash
python main.py
```

### Custom input file

```bash
python main.py --input data/my_locations.csv
```

### Custom output directory

```bash
python main.py --output-dir results/
```

### Enable live URL validation (slower, recommended for final QA)

```bash
python main.py --check-urls
```

### Dry run (load and validate input only, no scraping)

```bash
python main.py --dry-run
```

### All options

```
usage: main.py [-h] [--config CONFIG] [--input INPUT] [--output-dir OUTPUT_DIR]
               [--check-urls] [--dry-run]

Task 1 – Automated School Data Scraper

options:
  -h, --help            show this help message and exit
  --config CONFIG       Path to config YAML file (default: config/config.yaml)
  --input INPUT         Path to input CSV/Excel location file
  --output-dir OUTPUT_DIR
                        Directory to write output files
  --check-urls          Perform live HTTP check on each website (slow)
  --dry-run             Load and validate input only; do not scrape
```

---

## Output Files

All output is written to the `output/` directory (configurable in `config.yaml`).

### 1. `school_data_output.xlsx`
Main output file. Sheet name: `Schools`.  
Columns match the assignment template exactly:

| School | city | category | website | description | verification_status | address | phone |

### 2. `missing_data_report.xlsx`
Three sheets:

- **Schools Not Found** – locations where no schools could be discovered.
- **Missing Information** – schools where certain fields could not be collected.
- **Processing Errors** – records that failed due to technical issues.

Each sheet has: `Location Name | School Name | Missing Field(s) | Reason`

---

## Data Collection Strategy

1. **Google Places API** (primary) – Text Search by city + category → Place Details for all fields.
2. **SerpAPI** (fallback) – used when Places API quota is exhausted.
3. **Website scraping** (enrichment) – BeautifulSoup scrapes the school's own site for missing description and phone.

All records are validated for accuracy, duplicates are removed, and mandatory fields are checked before writing output.

---

## Logging

Logs are written to `logs/school_scraper_YYYYMMDD.log` (rotating, max 5 MB, 5 backups).  
Console output mirrors the log file.

---

## Dependencies

| Package | Version | Purpose |
|---------|---------|---------|
| requests | 2.31.0 | HTTP requests |
| beautifulsoup4 | 4.12.3 | HTML parsing |
| lxml | 5.1.0 | Fast HTML/XML parser |
| openpyxl | 3.1.2 | Excel file writing |
| pandas | 2.2.1 | Input file loading |
| pyyaml | 6.0.1 | Config file parsing |
| google-api-python-client | 2.120.0 | Google Places API |
| serpapi | 0.1.5 | SerpAPI fallback |

---

## Git Workflow

```bash
git add .
git commit -m "Initial commit: school data scraper"
git push origin main
```

Commit regularly with meaningful messages as you process batches.

---

## Quality Standards

- No fabricated, estimated, or guessed data.
- All data sourced from Google Places API, SerpAPI, or official school websites.
- Duplicate records removed before output.
- Mandatory fields validated; failures documented in the missing data report.
- Output column order, column names, and sheet names are never modified.
