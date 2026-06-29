import time
import logging
from datetime import datetime, timedelta

import requests

logger = logging.getLogger(__name__)

SAM_API_URL = "https://api.sam.gov/prod/opportunities/v2/search"
PAGE_SIZE = 1000  # SAM.gov max per request


def _fetch_paged(base_params):
    """Fetch every page for a single query; return (records, reported_total)."""
    results = []
    params = dict(base_params)
    params["offset"] = 0
    total = 0

    while True:
        try:
            response = requests.get(SAM_API_URL, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
        except requests.exceptions.HTTPError:
            logger.error("SAM.gov API HTTP error %s: %s", response.status_code, response.text[:300])
            break
        except requests.RequestException as e:
            # Redact the api_key if the exception text echoes the request URL.
            key = params.get("api_key", "")
            logger.error("SAM.gov API request failed: %s",
                         str(e).replace(key, "SAM-***") if key else str(e))
            break

        page = data.get("opportunitiesData") or []
        results.extend(page)
        total = data.get("totalRecords", 0)

        if len(results) >= total or len(page) < PAGE_SIZE:
            break

        params["offset"] += PAGE_SIZE
        time.sleep(0.5)  # be polite to the API

    return results, total


def fetch_opportunities(api_key, days_back=2, keyword=None, naics_codes=None,
                        set_aside=None, active_only=True):
    today = datetime.now()
    from_date = today - timedelta(days=days_back)

    base = {
        "api_key": api_key,
        "postedFrom": from_date.strftime("%m/%d/%Y"),
        "postedTo": today.strftime("%m/%d/%Y"),
        "limit": PAGE_SIZE,
    }
    if active_only:
        base["active"] = "Yes"
    if keyword:
        base["keyword"] = keyword
    if set_aside:
        base["typeOfSetAsideDescription"] = set_aside

    # SAM.gov v2 filters NAICS via the `ncode` parameter, which accepts only ONE
    # code per request (comma-separated values return zero results). Query each
    # code separately and combine, de-duplicating by noticeId.
    if naics_codes:
        codes = naics_codes if isinstance(naics_codes, list) else [naics_codes]
    else:
        codes = [None]

    all_opportunities = []
    seen_ids = set()

    for code in codes:
        params = dict(base)
        if code:
            params["ncode"] = code

        page_results, total = _fetch_paged(params)
        added = 0
        for opp in page_results:
            notice_id = opp.get("noticeId") or opp.get("id") or id(opp)
            if notice_id not in seen_ids:
                seen_ids.add(notice_id)
                all_opportunities.append(opp)
                added += 1

        logger.info(
            "NAICS %s: %d fetched (reported total %d), %d new — running total %d",
            code or "ALL", len(page_results), total, added, len(all_opportunities),
        )

    return all_opportunities
