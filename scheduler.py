"""
Run the crawler on a recurring schedule.

    python scheduler.py

Runs immediately on startup, then repeats at the interval set in config.yaml.
Press Ctrl+C to stop.
"""

import logging
import yaml
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from main import run
from watcher import run as run_watch

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/scheduler.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


if __name__ == "__main__":
    cfg = load_config()
    interval_hours = cfg.get("schedule", {}).get("interval_hours", 6)

    scheduler = BlockingScheduler(timezone="America/New_York")
    scheduler.add_job(
        run,
        trigger=IntervalTrigger(hours=interval_hours),
        id="sam_gov_crawler",
        name="SAM.gov opportunity crawler",
        replace_existing=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        run_watch,
        trigger=IntervalTrigger(hours=interval_hours),
        id="sam_gov_watcher",
        name="SAM.gov solicitation watcher",
        replace_existing=True,
        misfire_grace_time=300,
    )

    logger.info("Scheduler ready — harvest + watch every %d hour(s). Starting first run now…", interval_hours)
    run()        # immediate first harvest
    run_watch()  # immediate first watch check

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")
