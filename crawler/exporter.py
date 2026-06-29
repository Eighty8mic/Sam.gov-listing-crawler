import csv
import logging
import os
from datetime import datetime

logger = logging.getLogger(__name__)

FIELDNAMES = [
    "notice_id", "title", "type", "agency", "sub_tier", "office",
    "naics_code", "psc_code", "set_aside",
    "posted_date", "response_deadline",
    "city", "state",
    "contact_name", "contact_email", "contact_phone",
    "description", "url", "fetched_at",
]


def _flatten(opp):
    pop = opp.get("placeOfPerformance") or {}
    city = pop.get("city") or {}
    state = pop.get("state") or {}

    contacts = opp.get("pointOfContact") or []
    primary = next((c for c in contacts if c.get("type") == "primary"), contacts[0] if contacts else {})

    notice_id = opp.get("noticeId", "")
    desc = (opp.get("description") or "")[:500]

    return {
        "notice_id": notice_id,
        "title": opp.get("title", ""),
        "type": opp.get("type", ""),
        "agency": opp.get("fullParentPathName") or opp.get("departmentName", ""),
        "sub_tier": opp.get("subtierName", ""),
        "office": opp.get("officeName", ""),
        "naics_code": opp.get("naicsCode", ""),
        "psc_code": opp.get("classificationCode", ""),
        "set_aside": opp.get("typeOfSetAsideDescription") or opp.get("typeOfSetAside", ""),
        "posted_date": opp.get("postedDate", ""),
        "response_deadline": opp.get("responseDeadLine", ""),
        "city": city.get("name", "") if isinstance(city, dict) else "",
        "state": state.get("name", "") if isinstance(state, dict) else "",
        "contact_name": primary.get("fullName", ""),
        "contact_email": primary.get("email", ""),
        "contact_phone": primary.get("phone", ""),
        "description": desc,
        "url": f"https://sam.gov/opp/{notice_id}/view" if notice_id else "",
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }


def export_to_csv(opportunities, path="data/leads.csv"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_header = not os.path.exists(path)

    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()
        for opp in opportunities:
            writer.writerow(_flatten(opp))

    logger.info("Appended %d rows → %s", len(opportunities), path)


def export_to_sheets(opportunities, sheet_id, credentials_path):
    try:
        import gspread
        from google.oauth2.service_account import Credentials
    except ImportError:
        logger.error("Google Sheets export requires: pip install gspread google-auth")
        return

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_file(credentials_path, scopes=scopes)
    client = gspread.authorize(creds)
    sheet = client.open_by_key(sheet_id).sheet1

    if not sheet.get_all_values():
        sheet.append_row(FIELDNAMES)

    rows = [[_flatten(opp).get(f, "") for f in FIELDNAMES] for opp in opportunities]
    sheet.append_rows(rows, value_input_option="USER_ENTERED")
    logger.info("Appended %d rows → Google Sheets %s", len(opportunities), sheet_id)
