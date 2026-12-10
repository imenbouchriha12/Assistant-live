"""Qt/asyncio bridge tests: signal delivery, cancellation, threading."""

from __future__ import annotations

import asyncio
import threading
import time

from PySide6.QtCore import QObject, QThread, Slot
from PySide6.QtWidgets import QApplication

from core.async_runner import AsyncRunner
from core.exceptions import ValidationError


class Collector(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[object] = []
        self.errors: list[str] = []
        self.deltas: list[str] = []
        self.finished = 0
        self.main_thread = True

    def _check_thread(self) -> None:
        app = QApplication.instance()
        if app is not None and QThread.currentThread() != app.thread():
            self.main_thread = False

    @Slot(object)
    def on_success(self, value: object) -> None:
        self._check_thread()
        self.results.append(value)

    @Slot(str)
    def on_error(self, message: str) -> None:
        self._check_thread()
        self.errors.append(message)

    @Slot(str)
    def on_delta(self, text: str) -> None:
        self._check_thread()
        self.deltas.append(text)

    @Slot()
    def on_finished(self) -> None:
        self._check_thread()
        self.finished += 1


def pump_until(qapp, predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def wire(handle, collector: Collector) -> None:
    handle.succeeded.connect(collector.on_success)
    handle.failed.connect(collector.on_error)
    handle.delta.connect(collector.on_delta)
    handle.finished.connect(collector.on_finished)


def test_coroutine_result_is_delivered_on_the_gui_thread(qapp):
    runner = AsyncRunner()
    try:
        collector = Collector()

        async def work() -> int:
            await asyncio.sleep(0.05)
            return 42

        handle = runner.submit(work)
        wire(handle, collector)

        assert pump_until(qapp, lambda: collector.finished == 1)
        assert collector.results == [42]
        assert collector.errors == []
        assert collector.main_thread
    finally:
        runner.shutdown()


def test_cancelled_task_never_reports_success(qapp):
    runner = AsyncRunner()
    try:
        collector = Collector()

        async def slow() -> str:
            await asyncio.sleep(0.5)
            return "late"

        handle = runner.submit(slow)
        wire(handle, collector)
        handle.cancel()

        assert pump_until(qapp, lambda: collector.finished == 1)
        assert collector.results == []
        assert collector.errors == []
    finally:
        runner.shutdown()


def test_failure_is_mapped_to_a_user_message(qapp):
    runner = AsyncRunner()
    try:
        collector = Collector()

        async def fail() -> None:
            raise ValidationError("Answer is required.")

        handle = runner.submit(fail)
        wire(handle, collector)

        assert pump_until(qapp, lambda: collector.finished == 1)
        assert collector.results == []
        assert collector.errors == ["Answer is required."]
    finally:
        runner.shutdown()


def test_streaming_deltas_arrive_in_order(qapp):
    runner = AsyncRunner()
    try:
        collector = Collector()

        async def stream(emit) -> str:
            for part in ("Bon", "jour", " !"):
                emit(part)
                await asyncio.sleep(0.01)
            return "".join(("Bon", "jour", " !"))

        handle = runner.submit_stream(stream)
        wire(handle, collector)

        assert pump_until(qapp, lambda: collector.finished == 1)
        assert collector.deltas == ["Bon", "jour", " !"]
        assert collector.results == ["Bonjour !"]
        assert collector.main_thread
    finally:
        runner.shutdown()


def test_blocking_work_runs_off_the_gui_thread(qapp):
    runner = AsyncRunner()
    try:
        collector = Collector()
        caller = threading.current_thread().name

        def blocking() -> str:
            return threading.current_thread().name

        handle = runner.submit_blocking(blocking)
        wire(handle, collector)

        assert pump_until(qapp, lambda: collector.finished == 1)
        assert collector.results and collector.results[0] != caller
        assert str(collector.results[0]).startswith("copilot-io")
    finally:
        runner.shutdown()


def test_shutdown_rejects_new_work(qapp):
    runner = AsyncRunner()
    runner.shutdown()
    collector = Collector()
    handle = runner.submit(lambda: asyncio.sleep(0, result=1))
    wire(handle, collector)
    qapp.processEvents()
    deadline = time.monotonic() + 0.2
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert collector.results == []
    assert collector.finished == 0
