"""Unit tests for portfolio.config (v1.2: one section per market)."""

import pytest

from portfolio.config import load_settings

CONFIG = """
markets:
  PT:
    name: Portugal
    currency: EUR
    tickers: [EDP.LS, GALP.LS]
    benchmarks: [PSI20.LS]
  US:
    name: United States
    currency: USD
    tickers: [NVDA, KO]
    benchmarks: [^GSPC, ^NDX]
base_currency: EUR
risk_free_rates: {EUR: 0.0278, USD: 0.043}
fx_symbols: {USD: EURUSD=X}
start_date: "2018-01-01"
"""


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return load_settings(path)


def test_reads_each_market(settings):
    assert list(settings.markets) == ["PT", "US"]
    us = settings.markets["US"]
    assert us.name == "United States"
    assert us.currency == "USD"
    assert us.tickers == ["NVDA", "KO"]
    assert us.benchmarks == ["^GSPC", "^NDX"]


def test_currency_comes_from_the_market(settings):
    assert settings.currency("KO") == "USD"
    assert settings.currency("^NDX") == "USD"
    assert settings.currency("EDP.LS") == "EUR"
    assert settings.currency("UNKNOWN") == "EUR"  # falls back to the base currency


def test_risk_free_rate_per_currency(settings):
    assert settings.risk_free_rate_for("USD") == 0.043
    assert settings.risk_free_rate_for("EUR") == 0.0278
    assert settings.risk_free_rate == 0.0278  # base currency


def test_all_symbols_lists_every_market_and_the_fx_rate(settings):
    assert settings.all_symbols == [
        "EDP.LS", "GALP.LS", "NVDA", "KO", "PSI20.LS", "^GSPC", "^NDX", "EURUSD=X"
    ]


def test_requires_an_exchange_rate_for_each_foreign_market(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text(CONFIG.replace("fx_symbols: {USD: EURUSD=X}", ""), encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(path)


def test_snapshot_url_is_optional(settings, tmp_path):
    assert settings.snapshot_url is None  # CONFIG above has none
    path = tmp_path / "with_url.yaml"
    path.write_text(CONFIG + 'snapshot_url: "https://example.com/prices.csv"\n', encoding="utf-8")
    assert load_settings(path).snapshot_url == "https://example.com/prices.csv"


# --- v1.4: asset universe ---------------------------------------------------

def test_default_tickers_fall_back_to_the_whole_universe(settings):
    assert settings.markets["US"].default_tickers == ["NVDA", "KO"]  # CONFIG above has none


def test_default_tickers_are_read(tmp_path):
    path = tmp_path / "universe.yaml"
    path.write_text(CONFIG.replace("tickers: [NVDA, KO]", "tickers: [NVDA, KO, PG]\n    default_tickers: [KO]"),
                    encoding="utf-8")
    us = load_settings(path).markets["US"]
    assert us.tickers == ["NVDA", "KO", "PG"]
    assert us.default_tickers == ["KO"]


def test_a_default_outside_the_universe_is_an_error(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(CONFIG.replace("tickers: [NVDA, KO]", "tickers: [NVDA, KO]\n    default_tickers: [TSLA]"),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="TSLA"):
        load_settings(path)


def test_sector_lookup(tmp_path):
    path = tmp_path / "sectors.yaml"
    path.write_text(CONFIG + "sectors: {KO: Consumer Staples}\n", encoding="utf-8")
    s = load_settings(path)
    assert s.sector("KO") == "Consumer Staples"
    assert s.sector("NVDA") == "Unclassified"


def test_project_settings_name_and_classify_every_company():
    """The real config/settings.yaml: every company in a universe has a name and a sector."""
    s = load_settings()
    for market in s.markets.values():
        for ticker in market.tickers:
            assert ticker in s.display_names, f"{ticker} has no display name"
            assert s.sector(ticker) != "Unclassified", f"{ticker} has no sector"
        assert len(market.tickers) == len(set(market.tickers)), f"{market.name}: duplicate tickers"
