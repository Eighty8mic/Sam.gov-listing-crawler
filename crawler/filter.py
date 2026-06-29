import json
import logging
import os

logger = logging.getLogger(__name__)
SEEN_IDS_FILE = "data/seen_ids.json"


def _load_seen_ids():
    if os.path.exists(SEEN_IDS_FILE):
        with open(SEEN_IDS_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def _save_seen_ids(seen_ids):
    os.makedirs("data", exist_ok=True)
    with open(SEEN_IDS_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen_ids), f)


def filter_new(opportunities):
    """Return only opportunities not seen in previous runs; persist updated ID set."""
    seen_ids = _load_seen_ids()
    new_opps = []

    for opp in opportunities:
        notice_id = opp.get("noticeId") or opp.get("id")
        if notice_id and notice_id not in seen_ids:
            new_opps.append(opp)
            seen_ids.add(notice_id)

    _save_seen_ids(seen_ids)
    logger.info("%d new (of %d fetched)", len(new_opps), len(opportunities))
    return new_opps
