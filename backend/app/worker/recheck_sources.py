"""Weekly entrypoint:  python -m app.worker.recheck_sources

Tests every feed on the Potomac24 list, records each feed's health and updates organization statuses.
"""

import json
import logging
import sys

from app.db import SessionLocal, init_db


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    from app.api.sources import recheck

    with SessionLocal() as db:
        result = recheck(db)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
