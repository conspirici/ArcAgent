"""
trigger_task.py — fire a scheduled backend job on demand, right now, without
waiting for its Celery beat schedule (07:00 daily / every 30 min / hourly /
weekly). Useful for demos and manual testing.

Calls the task function directly (not .delay()/.apply_async()), so it runs
synchronously in this process and needs Postgres reachable via DATABASE_URL
but NOT a running Celery worker or Redis.

Usage (from the repo root, with your .env / venv active):
    python scripts/trigger_task.py daily            # the 07:00 orchestration (email sync, alerts, tier scoring, digest, ...)
    python scripts/trigger_task.py calendar          # the 30-min meeting-brief + notes-scan watcher
    python scripts/trigger_task.py hold_reminders     # the hourly stale-hold check
    python scripts/trigger_task.py weekly_monitor     # the weekly competitor price/stock re-scrape
    python scripts/trigger_task.py weekly_status      # the weekly client status reports
    python scripts/trigger_task.py all                # runs all five, in schedule order
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TASKS = {}


def _register():
    from backend.app.modules.intelligence import tasks as intelligence_tasks
    from backend.app.modules.orchestration import tasks

    TASKS["daily"] = ("Daily orchestration (07:00 UTC)", tasks.run_daily_orchestration)
    TASKS["calendar"] = ("Calendar watcher (every 30 min)", tasks.run_calendar_watcher)
    TASKS["hold_reminders"] = ("Hold reminders (hourly)", tasks.check_hold_reminders)
    TASKS["weekly_monitor"] = ("Weekly competitor monitor (Sun 03:00 UTC)", intelligence_tasks.run_weekly_product_monitor)
    TASKS["weekly_status"] = ("Weekly status reports (Mon 06:00 UTC)", tasks.run_weekly_status_reports)


def main():
    _register()
    if len(sys.argv) != 2 or sys.argv[1] not in {*TASKS.keys(), "all"}:
        print(__doc__)
        sys.exit(1)

    choice = sys.argv[1]
    to_run = list(TASKS.items()) if choice == "all" else [(choice, TASKS[choice])]

    for key, (label, fn) in to_run:
        print(f"\n=== Running: {label} ===")
        try:
            result = fn()
            print(f"--- Done ({key}). Result: {result!r}")
        except Exception as exc:
            print(f"!!! {key} raised: {exc!r}")
            raise


if __name__ == "__main__":
    main()
