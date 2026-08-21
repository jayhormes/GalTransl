from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any


def _utcnow_text() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AIAssistBackgroundJob:
    """Thread-safe telemetry shared by AI Assist background jobs."""

    def __init__(self, unit_label: str) -> None:
        self.job_id = uuid.uuid4().hex
        self.status = "pending"
        self.stage = "等待啟動"
        self.current_item = ""
        self.total_units = 0
        self.completed_units = 0
        self.unit_label = unit_label
        self.error = ""
        self.started_at = _utcnow_text()
        self.finished_at = ""
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self._started_monotonic = time.monotonic()
        self._finished_monotonic: float | None = None
        self._logs: deque[dict[str, str]] = deque(maxlen=200)
        self.add_log("info", "工作已建立，等待背景執行緒啟動")

    def add_log(self, level: str, message: str) -> None:
        text = str(message).strip()
        if not text:
            return
        with self.lock:
            self._logs.append(
                {
                    "ts": _utcnow_text(),
                    "level": str(level or "info"),
                    "message": text,
                }
            )

    def mark_running(self, *, total_units: int, stage: str) -> None:
        with self.lock:
            self.status = "running"
            self.total_units = max(0, int(total_units))
            self.completed_units = min(self.completed_units, self.total_units)
            self.stage = str(stage)
        self.add_log("info", stage)

    def set_progress(
        self,
        completed_units: int,
        *,
        total_units: int | None = None,
        stage: str | None = None,
        current_item: str | None = None,
    ) -> None:
        with self.lock:
            if total_units is not None:
                self.total_units = max(0, int(total_units))
            self.completed_units = max(0, int(completed_units))
            if self.total_units:
                self.completed_units = min(self.completed_units, self.total_units)
            if stage is not None:
                self.stage = str(stage)
            if current_item is not None:
                self.current_item = str(current_item)

    def request_stop(self) -> None:
        self.stop_event.set()
        self.add_log("warning", "已收到停止要求，正在安全結束目前工作")

    def mark_completed(self, message: str = "工作完成") -> None:
        with self.lock:
            self.status = "completed"
            if self.total_units:
                self.completed_units = self.total_units
            self.stage = "完成"
            self.finished_at = _utcnow_text()
            self._finished_monotonic = time.monotonic()
        self.add_log("success", message)

    def mark_stopped(self, message: str = "工作已停止") -> None:
        with self.lock:
            self.status = "stopped"
            self.stage = "已停止"
            self.finished_at = _utcnow_text()
            self._finished_monotonic = time.monotonic()
        self.add_log("warning", message)

    def mark_failed(self, error: Exception | str) -> None:
        message = str(error)
        with self.lock:
            self.status = "failed"
            self.stage = "失敗"
            self.error = message
            self.finished_at = _utcnow_text()
            self._finished_monotonic = time.monotonic()
        self.add_log("error", message)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            end = self._finished_monotonic or time.monotonic()
            elapsed = max(0.0, end - self._started_monotonic)
            speed_per_second = self.completed_units / elapsed if elapsed > 0 else 0.0
            remaining = max(0, self.total_units - self.completed_units)
            eta = (
                remaining / speed_per_second
                if self.status in {"pending", "running"} and speed_per_second > 0
                else None
            )
            progress = (
                (self.completed_units / self.total_units) * 100
                if self.total_units > 0
                else 0.0
            )
            return {
                "job_id": self.job_id,
                "status": self.status,
                "stage": self.stage,
                "current_item": self.current_item,
                "total_units": self.total_units,
                "completed_units": self.completed_units,
                "unit_label": self.unit_label,
                "progress_percent": round(progress, 1),
                "elapsed_seconds": round(elapsed, 1),
                "units_per_second": round(speed_per_second, 3),
                "units_per_minute": round(speed_per_second * 60, 2),
                "eta_seconds": round(eta) if eta is not None else None,
                "stop_requested": self.stop_event.is_set(),
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "error": self.error,
                "logs": list(self._logs),
            }
