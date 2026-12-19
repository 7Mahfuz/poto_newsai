"""Cron entrypoint:  python -m app.worker.run_pipeline [--force] [--trigger cron|manual]

Runs one full pipeline pass and exits. With --trigger cron it does nothing while "Automatic news" is switched off in
Settings (the default)."""

import argparse
import json
import logging
import sys

from app.db import init_db
from app.services.pipeline import AlreadyRunning, AutoOff, run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="fetch every active source, ignoring intervals")
    parser.add_argument("--trigger", default="cron")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    init_db()
    try:
        run = run_pipeline(trigger=args.trigger, force_fetch=args.force)
    except (AlreadyRunning, AutoOff) as e:
        print(f"Skipped: {e}")
        return 0
    print(json.dumps({"run": run.id, "status": run.status, "stats": run.stats, "errors": len(run.errors or [])}, indent=2, default=str))
    return 1 if run.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
