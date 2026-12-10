"""下單紀錄（JSON 檔案，原子寫入）。

舊版直接把訂單 dict 寫進 repo 根目錄的 ``order_record.json``，
甚至把檔案 commit 上 GitHub（公開 repo，包含真實交易紀錄）。
新版紀錄放在 ``<data_dir>/order_record.json``（預設 ``data/``，
已列入 `.gitignore`），寫入時先寫 temp 檔再 ``os.replace``，
避免程式中途崩潰寫出半個 JSON。
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class OrderStore:
    """交易紀錄的 JSON 檔案儲存（thread-safe、原子寫入、只保留最近 N 筆）。"""

    def __init__(self, path: Path | str, max_records: int = 500) -> None:
        self.path = Path(path)
        self.max_records = max_records
        self._lock = threading.Lock()

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def append(self, record: dict[str, Any]) -> dict[str, Any]:
        """附加一筆紀錄並回傳該筆（含時間戳記）。"""
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            **record,
        }
        with self._lock:
            records = self.load()
            records.append(entry)
            records = records[-self.max_records :]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".order_record-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(records, f, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        return entry
