"""Bridge asyncio coroutines and blocking work into Qt without freezing the UI.

A single background thread runs an asyncio event loop. UI code calls
``runner.submit(coro_factory)`` and connects to the returned handle's Qt
signals; callbacks are queued to the GUI thread automatically.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import traceback
from concurrent.futures import CancelledError as FutureCancelledError
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Coroutine

from PySide6.QtCore import QObject, Qt, Signal, Slot

from core.exceptions import to_user_message

logger = logging.getLogger(__name__)


class TaskHandle(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    delta = Signal(str)
    finished = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._future: Future | None = None
        self._cancel_hook: Callable[[], None] | None = None
        self._cancelled = False

    def cancel(self) -> None:
        """Cancel the pending work and ignore any late result."""
        self._cancelled = True
        if self._future is not None and not self._future.done():
            self._future.cancel()
        hook = self._cancel_hook
        if hook is not None:
            try:
                hook()
            except RuntimeError:
                pass


class AsyncRunner(QObject):
    """Owns one asyncio loop thread plus a small blocking-work thread pool."""

    # Delivery is queued back to the GUI thread so a task that finishes before
    # the caller connects its signals is never lost.
    _deliver_requested = Signal(object, str, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._deliver_requested.connect(self._deliver, Qt.QueuedConnection)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._run_loop, name="AsyncRunner", daemon=True
        )
        self._thread.start()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="copilot-io")
        self._pending: set[Future] = set()
        self._lock = threading.Lock()
        self._stopped = False

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
        finally:
            self._loop.close()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return self._loop

    def submit(self, coro_factory: Callable[[], Coroutine[Any, Any, Any]]) -> TaskHandle:
        """Schedule a coroutine factory on the background loop."""
        handle = TaskHandle()
        if self._stopped:
            handle.failed.emit("Application is shutting down.")
            handle.finished.emit()
            return handle

        async def _wrapped() -> Any:
            return await coro_factory()

        self._schedule(handle, _wrapped)
        return handle

    def submit_stream(
        self,
        coro_factory: Callable[[Callable[[str], None]], Coroutine[Any, Any, Any]],
    ) -> TaskHandle:
        """Schedule a coroutine that emits text deltas through ``handle.delta``."""
        handle = TaskHandle()
        if self._stopped:
            handle.failed.emit("Application is shutting down.")
            handle.finished.emit()
            return handle

        def emit_delta(text: str) -> None:
            self._deliver_requested.emit(handle, "delta", text)

        async def _wrapped() -> Any:
            return await coro_factory(emit_delta)

        self._schedule(handle, _wrapped)
        return handle

    def _schedule(self, handle: TaskHandle, factory: Callable[[], Coroutine[Any, Any, Any]]) -> None:
        task_ref: list[asyncio.Task | None] = [None]

        async def _runner() -> Any:
            task_ref[0] = asyncio.current_task()
            if handle._cancelled:  # noqa: SLF001 - cooperative hand-off
                raise asyncio.CancelledError
            return await factory()

        future = asyncio.run_coroutine_threadsafe(_runner(), self._loop)
        handle._cancel_hook = lambda: self._cancel_on_loop(task_ref[0])  # noqa: SLF001
        self._track(handle, future)

    def _cancel_on_loop(self, task: asyncio.Task | None) -> None:
        if task is None or task.done() or self._stopped:
            return

        def _cancel() -> None:
            if not task.done():
                task.cancel()

        try:
            self._loop.call_soon_threadsafe(_cancel)
        except RuntimeError:
            pass

    def submit_blocking(
        self, fn: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> TaskHandle:
        """Run synchronous work (parsing, embedding) on a worker thread."""
        handle = TaskHandle()
        if self._stopped:
            handle.failed.emit("Application is shutting down.")
            handle.finished.emit()
            return handle
        future = self._pool.submit(fn, *args, **kwargs)
        self._track(handle, future)
        return handle

    def _track(self, handle: TaskHandle, future: Future) -> None:
        handle._future = future
        with self._lock:
            self._pending.add(future)

        def _done(fut: Future) -> None:
            with self._lock:
                self._pending.discard(fut)
            try:
                result = fut.result()
            except (asyncio.CancelledError, FutureCancelledError):
                logger.debug("Task cancelled")
            except Exception as exc:  # noqa: BLE001 - boundary between threads and UI
                logger.error("Background task failed: %s\n%s", exc, traceback.format_exc())
                if not handle._cancelled:
                    self._deliver_requested.emit(handle, "failed", to_user_message(exc))
            else:
                if not handle._cancelled:
                    self._deliver_requested.emit(handle, "success", result)
            finally:
                self._deliver_requested.emit(handle, "finished", None)

        future.add_done_callback(_done)

    @Slot(object, str, object)
    def _deliver(self, handle: TaskHandle, kind: str, payload: Any) -> None:
        if kind == "success":
            handle.succeeded.emit(payload)
        elif kind == "failed":
            handle.failed.emit(payload)
        elif kind == "delta":
            handle.delta.emit(payload)
        else:
            handle.finished.emit()

    def shutdown(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        logger.debug("Stopping async runner")
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except RuntimeError:
            pass
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._thread.join(timeout=3.0)
