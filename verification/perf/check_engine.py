"""Print which engine produced each result ZIP / checkpoint (read-only).

    python -m verification.perf.check_engine <job_dir | result-aN.zip | checkpoint.sqlite3> ...
"""

import json
import sqlite3
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path


def engines(sqlite_path):
    with closing(sqlite3.connect(Path(sqlite_path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        meta = json.loads(db.execute("SELECT meta FROM job").fetchone()[0])
        done = db.execute("SELECT COUNT(*) FROM results").fetchone()[0]
    # A checkpoint without a record was written by the frozen V2 engine.
    return {"rows": done, "state": meta["state"], "engines": meta.get("engines") or "ORIGINAL_V2 (no record)"}


def inspect(path):
    path = Path(path)
    if path.is_dir():
        return {p.name: inspect(p) for p in sorted(path.glob("result-a*.zip"))}
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as folder:
            if "checkpoint.sqlite3" not in archive.namelist():
                return "no checkpoint in this ZIP"
            return engines(archive.extract("checkpoint.sqlite3", folder))
    return engines(path)


if __name__ == "__main__":
    print(json.dumps({arg: inspect(arg) for arg in sys.argv[1:]}, indent=1, ensure_ascii=False))
