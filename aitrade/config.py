"""全域設定：全部來自環境變數 / `.env`，程式碼裡不放任何金鑰。

向後相容舊版環境變數名稱：
- ``BINANCE_API_KEY`` / ``BINANCE_API_SECRET``（GUI 版原本用明文
  ``api_config.txt``；CLI 版用 ``binance_api`` / ``binance_secret``）
- ``GOOGLE_API_KEY``（新版），也接受 ``GEMINI_API_KEY`` /
  ``gemini_api_key``（舊版 ``gemini_api.py`` 用的小寫名稱）

安全預設（沒有任何真實交易會在不知情下發生）：
- ``BINANCE_TESTNET`` 預設 True（走 Binance 期貨 testnet）
- ``DRY_RUN`` 預設 True（只模擬下單，不送真實訂單）
- ``TRADING_ENABLED`` 預設 False（策略只分析、不下單）
- 要打開真實交易必須同時滿足：testnet 關閉 + DRY_RUN 關閉 +
  TRADING_ENABLED 開啟 + ``LIVE_TRADING_CONFIRMED=true``，
  否則啟動時就直接報錯拒絕。
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigError


class Settings(BaseSettings):
    """應用程式設定，全部由環境變數 / `.env` 注入。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Binance ---
    binance_api_key: str | None = Field(default=None, alias="BINANCE_API_KEY")
    binance_api_secret: str | None = Field(default=None, alias="BINANCE_API_SECRET")
    binance_testnet: bool = Field(default=True, alias="BINANCE_TESTNET")

    # --- Gemini ---
    google_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GOOGLE_API_KEY", "GEMINI_API_KEY", "gemini_api_key"),
    )
    gemini_model: str = Field(default="gemini-2.0-flash", alias="GEMINI_MODEL")
    gemini_fallback_models: list[str] = Field(
        default=["gemini-2.0-flash", "gemini-2.0-flash-lite"],
        alias="GEMINI_FALLBACK_MODELS",
    )
    gemini_max_rpm: int = Field(default=15, alias="GEMINI_MAX_RPM", ge=1, le=60)

    # --- 交易安全開關 ---
    trading_enabled: bool = Field(default=False, alias="TRADING_ENABLED")
    dry_run: bool = Field(default=True, alias="DRY_RUN")
    live_trading_confirmed: bool = Field(default=False, alias="LIVE_TRADING_CONFIRMED")

    # --- 交易參數 ---
    default_symbol: str = Field(default="ETHUSDT", alias="DEFAULT_SYMBOL")
    max_leverage: int = Field(default=20, alias="MAX_LEVERAGE", ge=1, le=125)
    default_leverage: int = Field(default=10, alias="DEFAULT_LEVERAGE", ge=1, le=125)
    max_notional_usdt: float = Field(default=100.0, alias="MAX_NOTIONAL_USDT", gt=0)
    strategy_interval_seconds: int = Field(default=120, alias="STRATEGY_INTERVAL_SECONDS", ge=10)
    kline_periods: list[str] = Field(default=["5m", "15m", "1h", "4h"], alias="KLINE_PERIODS")
    indicators: list[str] = Field(default=["MACD", "KDJ"], alias="INDICATORS")

    # --- LINE 通知（全部選填；不設定就靜默跳過，不會報錯）---
    line_channel_access_token: str | None = Field(default=None, alias="LINE_CHANNEL_ACCESS_TOKEN")
    line_target_id: str | None = Field(default=None, alias="LINE_TARGET_ID")

    # --- 本機資料與日誌 ---
    data_dir: Path = Field(default=Path("data"), alias="DATA_DIR")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    @model_validator(mode="after")
    def _leverage_within_cap(self) -> Settings:
        if self.default_leverage > self.max_leverage:
            raise ValueError(f"DEFAULT_LEVERAGE ({self.default_leverage}) 不可超過 MAX_LEVERAGE ({self.max_leverage})")
        return self

    @property
    def has_binance_keys(self) -> bool:
        return bool(self.binance_api_key and self.binance_api_secret)

    @property
    def is_live_trading(self) -> bool:
        """是否真的會把訂單送到 Binance 實盤（testnet / 模擬都不算）。"""
        return self.trading_enabled and not self.dry_run and not self.binance_testnet

    @property
    def trading_mode(self) -> str:
        if not self.trading_enabled:
            return "analysis-only"
        if self.dry_run:
            return "dry-run"
        return "testnet" if self.binance_testnet else "LIVE"

    def validate_for_trading(self) -> None:
        """在任何可能送出真實訂單前呼叫；不通過就直接拒絕啟動。"""
        if not self.trading_enabled:
            return
        if self.dry_run:
            return  # 模擬模式不需要金鑰、不碰真實帳戶
        if not self.has_binance_keys:
            raise ConfigError(
                "要開啟交易（TRADING_ENABLED=true 且 DRY_RUN=false），必須設定 BINANCE_API_KEY 與 BINANCE_API_SECRET。"
            )
        if not self.binance_testnet and not self.live_trading_confirmed:
            raise ConfigError(
                "實盤交易被安全開關擋下：請確認你真的要在 Binance 實盤下單，"
                "再設定 LIVE_TRADING_CONFIRMED=true。預設請使用 testnet 或 DRY_RUN=true。"
            )

    def validate_for_ai(self) -> None:
        if not self.google_api_key:
            raise ConfigError("要使用 AI 分析，必須設定 GOOGLE_API_KEY（舊版名稱 GEMINI_API_KEY 也可）。")

    def redacted(self) -> dict:
        """給日誌 / UI 顯示用的設定摘要，金鑰只顯示有無，不顯示值。"""
        return {
            "binance_testnet": self.binance_testnet,
            "has_binance_keys": self.has_binance_keys,
            "gemini_model": self.gemini_model,
            "trading_enabled": self.trading_enabled,
            "dry_run": self.dry_run,
            "trading_mode": self.trading_mode,
            "default_symbol": self.default_symbol,
            "default_leverage": self.default_leverage,
            "max_leverage": self.max_leverage,
            "max_notional_usdt": self.max_notional_usdt,
            "strategy_interval_seconds": self.strategy_interval_seconds,
            "line_configured": bool(self.line_channel_access_token and self.line_target_id),
        }


def load_settings(env_file: str | Path | None = None) -> Settings:
    """載入設定；`env_file` 預設讀取工作目錄下的 `.env`。"""
    if env_file is not None:
        return Settings(_env_file=env_file)
    return Settings()


def update_env_file(env_path: Path, updates: dict[str, str]) -> None:
    """把 `updates` 寫入 `.env`（保留其他既有行；值含空白或 `#` 時加引號）。

    用途：GUI 的「API 設定」對話框儲存時呼叫。絕對不要把金鑰寫進
    `api_config.txt` 或任何會被 commit 的檔案。
    """
    existing: dict[str, str] = {}
    order: list[str] = []
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.strip().startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            existing[key] = value.strip().strip('"').strip("'")
            order.append(key)
    for key, value in updates.items():
        if key not in existing:
            order.append(key)
        existing[key] = value
    lines = []
    for key in order:
        value = existing[key]
        if any(c in value for c in " #\"'"):
            value = '"' + value.replace('"', '\\"') + '"'
        lines.append(f"{key}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass
