"""Hilo secundario para ejecutar la comparación sin bloquear la interfaz."""

from __future__ import annotations

import threading
from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QObject, QThread, Signal

from core.diff_engine import compare_images
from core.models import DiffResult, MetadataComparison, ZoneRect


class CompareWorker(QObject):
    """Ejecuta compare_images en un QThread con soporte de cancelación."""

    finished = Signal(object)  # DiffResult
    failed = Signal(str)

    def __init__(
        self,
        orig_rgba: np.ndarray,
        corr_rgba: np.ndarray,
        zones: Sequence[ZoneRect],
        tolerance: int,
        metadata_comparison: Optional[MetadataComparison],
        previous_zone_mask: Optional[np.ndarray],
    ) -> None:
        super().__init__()
        self._orig = orig_rgba
        self._corr = corr_rgba
        self._zones = list(zones)
        self._tolerance = tolerance
        self._meta_cmp = metadata_comparison
        self._prev_mask = previous_zone_mask
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = compare_images(
                orig_rgba=self._orig,
                corr_rgba=self._corr,
                zones=self._zones,
                tolerance=self._tolerance,
                metadata_comparison=self._meta_cmp,
                previous_zone_mask=self._prev_mask,
                cancel_event=self.cancel_event,
            )
            self.finished.emit(result)
        except Exception as exc:  # pragma: no cover - defensa en hilo
            self.failed.emit(str(exc))


def start_compare_thread(
    orig_rgba: np.ndarray,
    corr_rgba: np.ndarray,
    zones: Sequence[ZoneRect],
    tolerance: int,
    metadata_comparison: Optional[MetadataComparison],
    previous_zone_mask: Optional[np.ndarray],
) -> tuple[QThread, CompareWorker]:
    """Crea y arranca un QThread con CompareWorker."""
    thread = QThread()
    worker = CompareWorker(
        orig_rgba=orig_rgba,
        corr_rgba=corr_rgba,
        zones=zones,
        tolerance=tolerance,
        metadata_comparison=metadata_comparison,
        previous_zone_mask=previous_zone_mask,
    )
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    return thread, worker
