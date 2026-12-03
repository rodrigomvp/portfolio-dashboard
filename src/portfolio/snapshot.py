"""Text snapshot of the price database: data/prices.csv.

A daily GitHub Action downloads the prices and publishes this CSV on the
repository's `data` branch, a single commit rewritten every day so the
repository does not grow. The app and the update script fetch it from there
and rebuild their SQLite database from it, so the app never calls Yahoo Finance.
"""

from __future__ import annotations

import shutil
import time
import urllib.request
from pathlib import Path

import pandas as pd

from portfolio.db import get_connection, init_db, upsert_prices

COLUMNS = ["ticker", "date", "open", "high", "low", "close", "volume"]


def export_csv(db_path: Path | str, csv_path: Path | str) -> int:
    """Write every stored price to `csv_path`, sorted by ticker and date. Returns the row count.

    Sorting keeps the daily git diff small: new rows land at the end of each
    ticker's block instead of reshuffling the file.
    """
    conn = get_connection(db_path)
    try:
        df = pd.read_sql_query(f"SELECT {', '.join(COLUMNS)} FROM prices ORDER BY ticker, date", conn)
    finally:
        conn.close()
    df.to_csv(csv_path, index=False, float_format="%.6f")
    return len(df)


def sync_from_csv(db_path: Path | str, csv_path: Path | str) -> bool:
    """Load the CSV into the database when the database is missing or older than the CSV.

    Returns True when rows were loaded. Safe to call on every start: an
    up-to-date database is left alone.
    """
    db_path, csv_path = Path(db_path), Path(csv_path)
    if not csv_path.exists():
        return False
    if db_path.exists() and db_path.stat().st_mtime >= csv_path.stat().st_mtime:
        return False

    conn = get_connection(db_path)
    try:
        init_db(conn)
        upsert_prices(conn, pd.read_csv(csv_path))
    finally:
        conn.close()
    return True


def fetch_snapshot(url: str, csv_path: Path | str, max_age_hours: float = 6) -> bool:
    """Download the published CSV to `csv_path` unless the local copy is recent.

    Returns True when a new file was written. If the download fails, or what
    arrives is not a price CSV, the existing file is left as it was.
    """
    csv_path = Path(csv_path)
    if csv_path.exists() and time.time() - csv_path.stat().st_mtime < max_age_hours * 3600:
        return False

    partial = csv_path.with_name(csv_path.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=30) as response, open(partial, "wb") as f:
            shutil.copyfileobj(response, f)
        with open(partial, encoding="utf-8") as f:
            if f.readline().strip() != ",".join(COLUMNS):
                raise ValueError("not a price snapshot")
    except (OSError, ValueError):  # OSError covers network errors and HTTP errors such as 404
        partial.unlink(missing_ok=True)
        return False

    partial.replace(csv_path)  # swap in one step: a half-written file is never read
    return True