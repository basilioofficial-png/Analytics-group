"""Offline, non-overwriting SQLite snapshots, recovery and health checks."""

import sys, sqlite3, os, json
from pathlib import Path
from datetime import datetime, timezone


def copy_db(source, target):
    source, target = Path(source), Path(target)
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as src:
        if src.execute("pragma integrity_check").fetchone()[0] != "ok":
            raise ValueError("Damaged source")
        src.execute("select id from events limit 1")
        target.touch(mode=0o600, exist_ok=False)
        try:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
                if dst.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Damaged copy")
        except Exception:
            target.unlink()
            raise


def health(db):
    age = dict(
        db.execute(
            "select source,round((julianday('now')-julianday(max(finished_utc)))*1440) from runs group by source"
        )
    )
    limits = {"events": 45, "bitrix": 45, "direct": 2160, "metrika": 2160}
    bad = [k for k, v in limits.items() if k not in age or age[k] > v]
    return dict(
        minutes_since_sync=age,
        stale=bad,
        integrity=db.execute("pragma quick_check").fetchone()[0],
    )


if __name__ == "__main__":
    os.umask(0o077)
    root = Path("private")
    db = root / "studio.sqlite"
    if sys.argv[1:] == ["backup"]:
        target = root / datetime.now(timezone.utc).strftime(
            "backup-%Y%m%dT%H%M%SZ.sqlite"
        )
        copy_db(db, target)
        print(target)
    elif sys.argv[1:2] == ["restore"] and len(sys.argv) == 4:
        copy_db(sys.argv[2], sys.argv[3])
    elif sys.argv[1:] == ["health"]:
        with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
            status = health(conn)
            print(json.dumps(status))
            if status["stale"] or status["integrity"] != "ok":
                sys.exit(1)
    else:
        raise SystemExit("backup | restore SOURCE NEW_FILE | health")
