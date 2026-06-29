import logging
import os
from datetime import datetime

import yaml
from dotenv import load_dotenv

from crawler.exporter import export_to_csv, export_to_sheets
from crawler.fetcher import fetch_opportunities
from crawler.filter import filter_new
from crawler.notifier import send_alert

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/crawler.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def run():
    cfg = load_config()
    api_key = os.getenv("SAM_API_KEY", "").strip()
    if not api_key:
        logger.error("SAM_API_KEY is not set. Add it to your .env file.")
        return

    search = cfg.get("search", {})
    output = cfg.get("output", {})
    alerts = cfg.get("alerts", {})
    sheets_cfg = output.get("google_sheets", {})

    keywords = search.get("keywords") or []
    naics = search.get("naics_codes") or []

    logger.info("=== SAM.gov crawler run started ===")
    opportunities = fetch_opportunities(
        api_key=api_key,
        days_back=search.get("days_back", 2),
        keyword=" ".join(keywords) if keywords else None,
        naics_codes=naics if naics else None,
        set_aside=search.get("set_aside") or None,
        active_only=search.get("active_only", True),
    )

    new_opps = filter_new(opportunities)
    if not new_opps:
        logger.info("No new opportunities found. Done.")
        return

    csv_path = output.get("csv_path", "data/leads.csv")
    if output.get("new_file_per_run"):
        base, ext = os.path.splitext(csv_path)
        csv_path = f"{base}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"

    export_to_csv(new_opps, csv_path)

    if sheets_cfg.get("enabled"):
        sheet_id = os.getenv("GOOGLE_SHEETS_ID", "")
        creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "google_credentials.json")
        if sheet_id:
            export_to_sheets(new_opps, sheet_id, creds_path)
        else:
            logger.warning("Google Sheets enabled but GOOGLE_SHEETS_ID not set.")

    if alerts.get("enabled"):
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_pass = os.getenv("SMTP_PASSWORD", "")
        alert_to = os.getenv("ALERT_TO", "")
        if smtp_user and smtp_pass and alert_to:
            send_alert(
                opportunities=new_opps,
                smtp_host=alerts.get("smtp_host", "smtp.gmail.com"),
                smtp_port=alerts.get("smtp_port", 587),
                smtp_user=smtp_user,
                smtp_password=smtp_pass,
                from_addr=smtp_user,
                to_addrs=alert_to,
                csv_path=csv_path,
            )
        else:
            logger.warning("Alerts enabled but SMTP_USER / SMTP_PASSWORD / ALERT_TO not fully set.")

    logger.info("=== Done. %d new leads saved to %s ===", len(new_opps), csv_path)


if __name__ == "__main__":
    run()
