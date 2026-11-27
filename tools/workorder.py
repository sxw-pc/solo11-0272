"""Run a hand-authored offline mixed-command fixture through the native ledger."""
import argparse
import json
from pathlib import Path

from nodeproof.store import connect, replay, run


def execute(db_path, fixture):
    inputs = json.loads(Path(fixture).read_text(encoding="utf-8"))
    db = connect(db_path)
    try:
        decisions = [{"event": row["input"]["event_id"], **run(db, row["command"], row["input"])} for row in inputs]
    finally:
        db.close()
    return {"decisions": decisions, "replay": replay(db_path)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture")
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    print(json.dumps(execute(args.db, args.fixture), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
