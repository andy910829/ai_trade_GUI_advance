"""設定測試：預設必須是最安全的組合；開實盤必須明確確認。"""

from __future__ import annotations

import pytest

from aitrade.config import Settings
from aitrade.errors import ConfigError


def test_defaults_are_safe(tmp_path, monkeypatch):
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    assert settings.binance_testnet is True
    assert settings.dry_run is True
    assert settings.trading_enabled is False
    assert settings.is_live_trading is False
    assert settings.trading_mode == "analysis-only"


def test_env_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("DEFAULT_SYMBOL", "BTCUSDT")
    monkeypatch.setenv("DEFAULT_LEVERAGE", "5")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    assert settings.default_symbol == "BTCUSDT"
    assert settings.default_leverage == 5


def test_legacy_gemini_env_name_accepted(tmp_path, monkeypatch):
    monkeypatch.setenv("gemini_api_key", "test-key")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    assert settings.google_api_key == "test-key"


def test_live_trading_without_confirmation_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("BINANCE_API_KEY", "key")
    monkeypatch.setenv("BINANCE_API_SECRET", "secret")
    monkeypatch.setenv("BINANCE_TESTNET", "false")
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("TRADING_ENABLED", "true")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    with pytest.raises(ConfigError, match="LIVE_TRADING_CONFIRMED"):
        settings.validate_for_trading()


def test_live_trading_with_confirmation_passes(tmp_path, monkeypatch):
    monkeypatch.setenv("BINANCE_API_KEY", "key")
    monkeypatch.setenv("BINANCE_API_SECRET", "secret")
    monkeypatch.setenv("BINANCE_TESTNET", "false")
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_TRADING_CONFIRMED", "true")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    settings.validate_for_trading()  # 不應拋錯
    assert settings.is_live_trading is True


def test_trading_without_keys_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("TRADING_ENABLED", "true")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    with pytest.raises(ConfigError, match="BINANCE_API_KEY"):
        settings.validate_for_trading()


def test_dry_run_needs_no_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_ENABLED", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    settings.validate_for_trading()  # 不應拋錯


def test_leverage_cap_enforced(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_LEVERAGE", "10")
    monkeypatch.setenv("DEFAULT_LEVERAGE", "20")
    with pytest.raises(Exception):
        Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)


def test_redacted_never_contains_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("BINANCE_API_KEY", "super-secret-key")
    monkeypatch.setenv("BINANCE_API_SECRET", "super-secret-secret")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    assert "super-secret-key" not in str(settings.redacted())
    assert "super-secret-secret" not in str(settings.redacted())
