"""
Watch specific SAM.gov solicitations for status changes.

    python watcher.py

Tracks each solicitation number listed under `watch:` in config.yaml and alerts
(email) when a presolicitation becomes a live solicitation, documents are attached,
the notice type changes, or the response deadline moves. State is persisted per
solicitation number in data/watch_state.json.

The first time a solicitation is seen, the current state is recorded as a baseline
and no alert is sent — alerts fire only on subsequent *changes*.
"""

import json
import logging
import os
from datetime import datetime, timedelta

import requests
import yaml
from dotenv import load_dotenv

from crawler.notifier import send_watch_alert, send_deadline_alert
from crawler import intake

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/watcher.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

SAM_API_URL = "https://api.sam.gov/prod/opportunities/v2/search"
STATE_FILE = "data/watch_state.json"


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def _fetch_by_solnum(api_key, solnum, days_back=180):
    # SAM.gov caps the postedFrom..postedTo span at 1 year; 180 days comfortably
    # covers a solicitation's presol → RFQ → award lifecycle while staying under it.
    today = datetime.now()
    frm = today - timedelta(days=days_back)
    params = {
        "api_key": api_key,
        "postedFrom": frm.strftime("%m/%d/%Y"),
        "postedTo": today.strftime("%m/%d/%Y"),
        "limit": 100,
        "offset": 0,
        "solnum": solnum,
    }
    try:
        r = requests.get(SAM_API_URL, params=params, timeout=30)
        r.raise_for_status()
        return r.json().get("opportunitiesData", []) or []
    except requests.exceptions.HTTPError:
        # Log status + API error body only — never the request URL (it carries the api_key).
        logger.error("Watch fetch for %s failed: HTTP %s — %s",
                     solnum, r.status_code, (r.text or "")[:200])
        return None
    except requests.RequestException as e:
        # Redact the api_key in case it appears in the exception's URL text.
        logger.error("Watch fetch for %s failed: %s", solnum,
                     str(e).replace(api_key, "SAM-***") if api_key else str(e))
        return None  # signal error so we keep the prior baseline


def _snapshot(notices):
    """Reduce raw notices to the fields we track, keyed by noticeId."""
    snap = {}
    for o in notices:
        nid = o.get("noticeId")
        if not nid:
            continue
        snap[nid] = {
            "type": o.get("type"),
            "title": o.get("title"),
            "postedDate": o.get("postedDate"),
            "responseDeadLine": o.get("responseDeadLine"),
            "resourceLinks": len(o.get("resourceLinks") or []),
            "url": o.get("uiLink") or f"https://sam.gov/opp/{nid}/view",
        }
    return snap


def _diff(label, solnum, prev, curr):
    """Compare previous vs current snapshot; return a list of change dicts."""
    changes = []
    for nid, c in curr.items():
        p = prev.get(nid)
        if p is None:
            changes.append({
                "label": label, "solnum": solnum, "change": "NEW NOTICE",
                "detail": f"{c['type']} — '{(c['title'] or '')[:60]}' "
                          f"(due {c['responseDeadLine'] or 'n/a'}, {c['resourceLinks']} docs)",
                "url": c["url"],
            })
            continue
        if c["type"] != p.get("type"):
            changes.append({
                "label": label, "solnum": solnum, "change": "TYPE CHANGED",
                "detail": f"{p.get('type')} → {c['type']}", "url": c["url"],
            })
        if c["resourceLinks"] > p.get("resourceLinks", 0):
            changes.append({
                "label": label, "solnum": solnum, "change": "DOCUMENTS ATTACHED",
                "detail": f"{p.get('resourceLinks', 0)} → {c['resourceLinks']} document(s)",
                "url": c["url"],
            })
        if c["responseDeadLine"] != p.get("responseDeadLine"):
            changes.append({
                "label": label, "solnum": solnum, "change": "DEADLINE CHANGED",
                "detail": f"{p.get('responseDeadLine')} → {c['responseDeadLine']}",
                "url": c["url"],
            })
    return changes


def run():
    cfg = load_config()
    watch = cfg.get("watch", {})
    if not watch.get("enabled"):
        logger.info("Watch disabled in config.yaml. Nothing to do.")
        return

    watched = watch.get("solicitations") or []
    if not watched:
        logger.info("No solicitations in watch list.")
        return

    api_key = os.getenv("SAM_API_KEY", "").strip()
    if not api_key:
        logger.error("SAM_API_KEY not set.")
        return

    shred_enabled = watch.get("shred_on_new_docs", False)
    shredder_script = watch.get("shredder_script", "")
    deadline_alert_days = sorted(watch.get("deadline_alert_days") or [], reverse=True)

    state = _load_state()
    all_changes = []
    attachments = []
    deadline_reminders = []

    for w in watched:
        solnum = str(w.get("number", "")).strip()
        label = w.get("label") or solnum
        if not solnum:
            continue

        notices = _fetch_by_solnum(api_key, solnum)
        if notices is None:
            continue  # fetch error already logged; keep prior baseline untouched

        by_id = {o.get("noticeId"): o for o in notices}
        curr = _snapshot(notices)
        prev_entry = state.get(solnum)

        if prev_entry is None:
            logger.info("Baseline established for %s (%s): %d notice(s), types=%s",
                        solnum, label, len(curr), [v["type"] for v in curr.values()])
        else:
            prev_notices = prev_entry.get("notices", {})
            ch = _diff(label, solnum, prev_notices, curr)
            if ch:
                logger.info("%d change(s) detected on %s", len(ch), solnum)
                all_changes.extend(ch)
                # Auto-shred: if a notice posted new documents, download them and
                # extract a requirements matrix to attach to the alert.
                if shred_enabled and shredder_script:
                    for nid, c in curr.items():
                        prev_docs = prev_notices.get(nid, {}).get("resourceLinks", 0)
                        if c["resourceLinks"] > prev_docs and by_id.get(nid):
                            try:
                                dest = os.path.join("data", "rfq_intake", solnum)
                                res = intake.process_new_documents(
                                    api_key, by_id[nid], dest, shredder_script, logger)
                                attachments.extend(res["matrices"])
                                logger.info("Auto-shred %s: %d doc(s) downloaded, %d matrix(es)",
                                            solnum, len(res["downloaded"]), len(res["matrices"]))
                            except Exception as e:
                                logger.error("Auto-shred failed for %s: %s", solnum, e)
            else:
                logger.info("No change on %s (%s).", solnum, label)

        alerts_sent = (prev_entry or {}).get("deadline_alerts_sent", [])
        state[solnum] = {
            "label": label,
            "last_checked": datetime.now().isoformat(timespec="seconds"),
            "notices": curr,
            "deadline_alerts_sent": alerts_sent,
        }

        # Deadline countdown reminders — fire once per threshold per notice.
        if deadline_alert_days:
            now = datetime.now()
            for nid, c in curr.items():
                raw_dl = c.get("responseDeadLine")
                if not raw_dl:
                    continue
                try:
                    dl = datetime.fromisoformat(raw_dl.replace("Z", "+00:00")).replace(tzinfo=None)
                except (ValueError, TypeError):
                    continue
                days_left = (dl.date() - now.date()).days
                if days_left < 0:
                    continue  # deadline already passed — no reminder
                for threshold in deadline_alert_days:
                    key = f"{nid}:{threshold}"
                    if days_left <= threshold and key not in alerts_sent:
                        deadline_reminders.append({
                            "label": label,
                            "solnum": solnum,
                            "days_remaining": days_left,
                            "deadline_str": dl.strftime("%Y-%m-%d %H:%M"),
                            "url": c.get("url", "#"),
                            "_state_key": solnum,
                            "_alert_key": key,
                        })
                        logger.info("Deadline reminder queued for %s: %d day(s) left (threshold %d)",
                                    solnum, days_left, threshold)
                        break  # only queue the most urgent unsent threshold per notice

    _save_state(state)

    if deadline_reminders:
        alerts = cfg.get("alerts", {})
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_pass = os.getenv("SMTP_PASSWORD", "")
        alert_to = os.getenv("ALERT_TO", "")
        if smtp_user and smtp_pass and alert_to:
            send_deadline_alert(
                reminders=deadline_reminders,
                smtp_host=alerts.get("smtp_host", "smtp.gmail.com"),
                smtp_port=alerts.get("smtp_port", 587),
                smtp_user=smtp_user, smtp_password=smtp_pass,
                from_addr=smtp_user, to_addrs=alert_to,
            )
            # Mark these thresholds as sent so they don't repeat.
            state = _load_state()
            for r in deadline_reminders:
                entry = state.get(r["_state_key"])
                if entry is not None:
                    sent = entry.setdefault("deadline_alerts_sent", [])
                    if r["_alert_key"] not in sent:
                        sent.append(r["_alert_key"])
            _save_state(state)
        else:
            logger.warning("Deadline reminder due but SMTP_USER / SMTP_PASSWORD / ALERT_TO not set.")
        print(f"\n=== WATCH: {len(deadline_reminders)} deadline reminder(s) sent ===")
        for r in deadline_reminders:
            print(f"  [DEADLINE] {r['label']} — {r['days_remaining']} day(s) left (due {r['deadline_str']})")

    if all_changes:
        alerts = cfg.get("alerts", {})
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_pass = os.getenv("SMTP_PASSWORD", "")
        alert_to = os.getenv("ALERT_TO", "")
        if smtp_user and smtp_pass and alert_to:
            send_watch_alert(
                changes=all_changes,
                smtp_host=alerts.get("smtp_host", "smtp.gmail.com"),
                smtp_port=alerts.get("smtp_port", 587),
                smtp_user=smtp_user, smtp_password=smtp_pass,
                from_addr=smtp_user, to_addrs=alert_to,
                attachments=attachments or None,
            )
        else:
            logger.warning("Changes detected but SMTP_USER / SMTP_PASSWORD / ALERT_TO not fully set.")
        print(f"\n=== WATCH: {len(all_changes)} change(s) detected ===")
        for c in all_changes:
            print(f"  [{c['change']}] {c['label']} — {c['detail']}")
        if attachments:
            print(f"  + {len(attachments)} requirements matrix(es) attached: "
                  + ", ".join(os.path.basename(a) for a in attachments))
    else:
        print("\n=== WATCH: no changes (baselines current) ===")


if __name__ == "__main__":
    run()
