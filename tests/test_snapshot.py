"""Unit tests for portfolio.snapshot (Phase 5: CSV snapshot for production)."""

import os

import pandas as pd
import pytest

from portfolio import db, snapshot


def _write_db(path, rows):
    conn = db.get_connection(path)
    db.init_db(conn)
    db.upsert_prices(conn, pd.DataFrame(rows))
    conn.close()


ROWS = {
    "ticker": ["BBB", "AAA", "AAA"],
    "date": pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-02"]),
    "open": [1.0, 2.0, 3.0],
    "high": [1.0, 2.0, 3.0],
    "low": [1.0, 2.0, 3.0],
    "close": [20.0, 11.0, 10.0],
    "volume": [300, 200, 100],
}


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "prices.db", tmp_path / "prices.csv"


def _count(path):
    conn = db.get_connection(path)
    n = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    conn.close()
    return n


def test_export_writes_every_row_sorted(paths):
    db_path, csv_path = paths
    _write_db(db_path, ROWS)
    assert snapshot.export_csv(db_path, csv_path) == 3
    df = pd.read_csv(csv_path)
    assert list(df.columns) == snapshot.COLUMNS
    assert list(zip(df["ticker"], df["date"])) == [
        ("AAA", "2024-01-02"), ("AAA", "2024-01-03"), ("BBB", "2024-01-02")
    ]


def test_round_trip_rebuilds_the_same_prices(paths, tmp_path):
    db_path, csv_path = paths
    _write_db(db_path, ROWS)
    snapshot.export_csv(db_path, csv_path)
    new_db = tmp_path / "rebuilt.db"
    assert snapshot.sync_from_csv(new_db, csv_path) is True
    conn = db.get_connection(new_db)
    prices = db.load_close_prices(conn, ["AAA", "BBB"])
    conn.close()
    assert prices.loc["2024-01-02", "AAA"] == 10.0
    assert prices.loc["2024-01-02", "BBB"] == 20.0


def test_sync_does_nothing_without_a_csv(paths):
    db_path, csv_path = paths
    assert snapshot.sync_from_csv(db_path, csv_path) is False
    assert not db_path.exists()


def test_sync_skips_an_up_to_date_database(paths):
    db_path, csv_path = paths
    _write_db(db_path, ROWS)
    snapshot.export_csv(db_path, csv_path)
    now = os.path.getmtime(csv_path)
    os.utime(db_path, (now + 10, now + 10))  # database newer than the CSV
    assert snapshot.sync_from_csv(db_path, csv_path) is False


def test_sync_loads_a_newer_csv(paths):
    db_path, csv_path = paths
    _write_db(db_path, {k: v[:1] for k, v in ROWS.items()})  # only one row
    pd.DataFrame(ROWS).assign(date=lambda d: d["date"].dt.strftime("%Y-%m-%d")).to_csv(csv_path, index=False)
    now = os.path.getmtime(db_path)
    os.utime(csv_path, (now + 10, now + 10))  # CSV newer, e.g. after a git pull
    assert snapshot.sync_from_csv(db_path, csv_path) is True
    assert _count(db_path) == 3


# --- fetch_snapshot (v1.4: the CSV lives on the `data` branch) -------------

HEADER = ",".join(snapshot.COLUMNS)


@pytest.fixture
def published(tmp_path):
    """A CSV standing in for the one on the data branch, reached through a file:// URL."""
    path = tmp_path / "published.csv"
    path.write_text(HEADER + "\nAAA,2024-01-02,1,1,1,10,100\n", encoding="utf-8")
    return path


def _age(path, hours):
    old = os.path.getmtime(path) - hours * 3600
    os.utime(path, (old, old))


def test_fetch_downloads_when_there_is_no_local_copy(published, tmp_path):
    local = tmp_path / "prices.csv"
    assert snapshot.fetch_snapshot(published.as_uri(), local) is True
    assert local.read_text(encoding="utf-8") == published.read_text(encoding="utf-8")


def test_fetch_skips_a_recent_local_copy(published, tmp_path):
    local = tmp_path / "prices.csv"
    local.write_text(HEADER + "\n", encoding="utf-8")
    assert snapshot.fetch_snapshot(published.as_uri(), local, max_age_hours=6) is False
    assert local.read_text(encoding="utf-8") == HEADER + "\n"  # untouched


def test_fetch_replaces_an_old_local_copy(published, tmp_path):
    local = tmp_path / "prices.csv"
    local.write_text(HEADER + "\n", encoding="utf-8")
    _age(local, hours=7)
    assert snapshot.fetch_snapshot(published.as_uri(), local, max_age_hours=6) is True
    assert "AAA" in local.read_text(encoding="utf-8")


def test_failed_download_keeps_the_old_file(tmp_path):
    local = tmp_path / "prices.csv"
    local.write_text(HEADER + "\n", encoding="utf-8")
    _age(local, hours=7)
    missing = (tmp_path / "nowhere.csv").as_uri()
    assert snapshot.fetch_snapshot(missing, local) is False
    assert local.read_text(encoding="utf-8") == HEADER + "\n"
    assert list(tmp_path.glob("*.part")) == []  # nothing half-written left behind


def test_something_that_is_not_a_price_csv_is_rejected(tmp_path):
    page = tmp_path / "error.html"
    page.write_text("<html>404: Not Found</html>", encoding="utf-8")
    local = tmp_path / "prices.csv"
    assert snapshot.fetch_snapshot(page.as_uri(), local) is False
    assert not local.exists()
