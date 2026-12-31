# SAM.gov Listing Crawler — Dee be Industries

Automated federal opportunity pipeline for a **Veteran-Owned Small Business (VOSB)** specializing in janitorial, facilities, and related trades. Crawls SAM.gov every 6 hours, watches active solicitations for changes, sends deadline countdown alerts, and provides an interactive Streamlit dashboard to review documents, manage the bid pipeline, and edit proposal templates.

---

## Features

| Module | What it does |
|---|---|
| **Crawler** (`main.py`) | Fetches opportunities from the SAM.gov v2 API across 22 NAICS codes, deduplicates, and appends to `data/leads.csv` |
| **Watcher** (`watcher.py`) | Tracks specific solicitation numbers for status changes (presol → RFQ, new attachments, deadline shifts) and sends HTML email alerts |
| **Deadline Alerts** | Fires countdown reminders at configurable thresholds (default: 7 / 3 / 1 day before response deadline) — each threshold fires once per notice |
| **RFP Shredder** | When new documents post, auto-downloads PDFs and extracts a compliance-requirements matrix CSV via Claude (`rfp_shredder/shred.py`) |
| **Dashboard** (`dashboard.py`) | 5-tab Streamlit UI — Overview, Leads browser, Watchboard, Documents viewer/editor, Pipeline approval |

---

## NAICS Codes Covered

The crawler targets 22 codes across janitorial, building trades, security, food service, laundry, moving, equipment maintenance, and environmental remediation — designed to surface bids where licensed subcontractors do the skilled work.

| Category | NAICS |
|---|---|
| Janitorial / Facilities | 561720, 561740, 561790, 561210, 561730 |
| Pest Control | 561710 |
| Building Trades | 238210, 238220, 238320, 238350, 238990, 238910 |
| Security | 561612, 561621 |
| Food / Hospitality | 722310, 812331, 812332 |
| Moving / Logistics | 484210 |
| Equipment Maintenance | 811310, 811412 |
| Waste / Environmental | 562111, 562910 |

---

## Quick Start

### 1. Clone and install

```bash
git clone https://github.com/Eighty8mic/Sam.gov-listing-crawler.git
cd Sam.gov-listing-crawler
python -m pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Fill in SAM_API_KEY, SMTP_USER, SMTP_PASSWORD, ALERT_TO
```

Get a free SAM.gov API key at [sam.gov/profile/details](https://sam.gov/profile/details).  
For Gmail alerts use an [App Password](https://myaccount.google.com/apppasswords), not your login password.

### 3. Configure search parameters

Edit `config.yaml` to adjust:
- `schedule.interval_hours` — how often the crawler runs (default: 6)
- `search.days_back` — rolling window for new postings (default: 2)
- `search.set_aside` — filter by set-aside type (e.g. `"Small Business"`)
- `watch.solicitations` — list of sol numbers to monitor for changes
- `watch.deadline_alert_days` — reminder thresholds (default: `[7, 3, 1]`)

### 4. Run

```bash
# One-shot crawl (fetch new leads)
python main.py

# Check watched solicitations for changes
python watcher.py

# Launch the dashboard
python -m streamlit run dashboard.py
```

---

## Dashboard

Open [http://localhost:8501](http://localhost:8501) after launching.

| Tab | Purpose |
|---|---|
| **Overview** | Deadline tracker, bid count metrics, recent leads |
| **Leads** | Filter/search all leads by NAICS category, set-aside, state, keyword; add to watch list |
| **Watchboard** | Live status of watched solicitations with inline pipeline status updates |
| **Documents** | Inline PDF viewer, editable compliance matrix (Y/N/N/A per requirement), proposal template editor with `{{PLACEHOLDER}}` highlighting |
| **Pipeline** | Proposal section checklist, approval gate, submitted/awarded tracking |

---

## Automated Scheduling (Windows)

The repo includes a Task Scheduler task (`SAMgov_Solicitation_Watcher`) that runs `watcher.py` every 6 hours. To set up the crawler on the same schedule:

```bash
# Register a scheduled task (run once, then it repeats)
schtasks /Create /TN "SAMgov_Crawler" /TR "python C:\path\to\main.py" /SC HOURLY /MO 6 /ST 08:00
```

Or use the built-in APScheduler (`scheduler.py`) to run both in-process:

```bash
python scheduler.py
```

---

## Project Structure

```
├── main.py                # Crawler entry point
├── watcher.py             # Solicitation change watcher + deadline alerts
├── scheduler.py           # APScheduler wrapper (runs crawler on interval)
├── dashboard.py           # Streamlit dashboard
├── config.yaml            # All tunable settings
├── .env.example           # Environment variable template
├── requirements.txt
├── crawler/
│   ├── fetcher.py         # SAM.gov API calls
│   ├── filter.py          # Dedup and active-only filtering
│   ├── exporter.py        # CSV + Google Sheets output
│   ├── notifier.py        # Email alerts (change + deadline)
│   └── intake.py          # PDF download + RFP shredder integration
└── data/                  # Runtime outputs (gitignored)
    ├── leads.csv
    ├── watch_state.json
    ├── pipeline_state.json
    └── rfq_intake/        # Downloaded PDFs + compliance matrices
```

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `SAM_API_KEY` | Yes | SAM.gov public API key |
| `SMTP_USER` | For alerts | Gmail or Outlook address |
| `SMTP_PASSWORD` | For alerts | App password (Gmail) or login password (Outlook) |
| `ALERT_TO` | For alerts | Comma-separated recipient list |
| `GOOGLE_SHEETS_ID` | Optional | Google Sheets ID for live export |
| `GOOGLE_CREDENTIALS_PATH` | Optional | Path to service account JSON |

---

## License

Private repository — Dee be Industries LLC. Not licensed for redistribution.
