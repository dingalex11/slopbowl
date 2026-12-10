"""Delete expired Buzzpoint challenges, banks and runs.

Run after the retention window (``CHALLENGE_RETENTION_DAYS``, 30 by default) from a
scheduler or manually:

    python scripts/purge_challenges.py --limit 100
"""

from __future__ import annotations

import argparse
import json
import sys

from services.challenge_service import purge_expired_challenges


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=50, help="maximum challenges per run")
    args = parser.parse_args()
    report = purge_expired_challenges(limit=args.limit)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
