"""Thread-safe orchestration of a live logging session for the GUI.

Wraps LiveLogger on a background thread and reports progress through a
queue.Queue so a Tkinter main loop can drain it via root.after(...)
without touching widgets from a non-main thread.
"""

import queue
import threading
from dataclasses import dataclass

from ve_autotune.config import Config
from ve_autotune.logger import DEFAULT_MAX_CONSECUTIVE_ERRORS, LiveLogger, TooManyConsecutiveErrors
from ve_autotune.logging_session import LogSessionError, prepare_log_session


@dataclass
class SampleMsg:
    row: dict


@dataclass
class ErrorMsg:
    message: str


@dataclass
class DoneMsg:
    count: int


class LogController:
    def __init__(self, cfg: Config, max_consecutive_errors: int = DEFAULT_MAX_CONSECUTIVE_ERRORS):
        self._cfg = cfg
        self._max_consecutive_errors = max_consecutive_errors
        self._queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> LogSessionError | None:
        if self._thread is not None and self._thread.is_alive():
            return LogSessionError("already running")

        session = prepare_log_session(self._cfg)
        if isinstance(session, LogSessionError):
            return session

        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(session,), daemon=True)
        self._thread.start()
        return None

    def _run(self, session) -> None:
        live_logger = LiveLogger(
            session.protocol,
            session.channels,
            self._cfg,
            max_consecutive_errors=self._max_consecutive_errors,
        )
        count = 0
        try:
            count = live_logger.run(
                self._cfg.log_path,
                self._stop_event,
                on_sample=lambda row: self._queue.put(SampleMsg(row)),
            )
        except TooManyConsecutiveErrors as e:
            self._queue.put(ErrorMsg(str(e)))
            count = live_logger.last_count
        except Exception as e:  # noqa: BLE001 - surface any failure to the GUI, never crash silently
            self._queue.put(ErrorMsg(str(e)))
            count = live_logger.last_count
        finally:
            session.serial_conn.close()
        self._queue.put(DoneMsg(count))

    def stop(self) -> None:
        self._stop_event.set()

    def stop_and_join(self, timeout: float | None = None) -> bool:
        """Request stop and block until the background thread has
        actually finished (flushed and closed its CSV file and serial
        port), or ``timeout`` seconds have passed.

        Use this instead of a bare ``stop()`` wherever the caller is
        about to exit or tear something down right after -- a bare
        ``stop()`` only sets a flag; it does not wait for the write loop
        to notice, so a process exit (or in the GUI, destroying the
        window) immediately afterwards can race the background thread
        and kill it before its ``with open(...)`` block ever flushes.

        Returns True if the thread had already finished or finished
        within the timeout, False if it is still running when this
        returns (the caller decides what to do then -- the thread is a
        daemon, so the process can still exit, just with that same risk
        of losing unflushed data).
        """
        self.stop()
        if self._thread is None:
            return True
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def poll(self) -> list[SampleMsg | ErrorMsg | DoneMsg]:
        messages: list[SampleMsg | ErrorMsg | DoneMsg] = []
        while True:
            try:
                messages.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return messages


# Live-preview helpers (display only -- never written to the CSV log).
STOICH_GASOLINE = 14.7


def lambda_to_afr(lambda_value: float, stoich: float = STOICH_GASOLINE) -> float:
    return lambda_value * stoich


def format_preview_lambda_afr(lambda_value: float) -> str:
    return f"{lambda_value:.3f}  (AFR {lambda_to_afr(lambda_value):.1f})"


# Decimal places shown in the live preview per channel (display only; the CSV keeps full precision).
_PREVIEW_DECIMALS = {
    "RPMValue": 0,
    "MAPValue": 1,
    "TPSValue": 1,
    "coolant": 1,
    "intake": 1,
    "VBatt": 2,
}


def format_preview_value(key: str, value: float) -> str:
    if key == "lambdaValue":
        return format_preview_lambda_afr(value)
    decimals = _PREVIEW_DECIMALS.get(key)
    return str(value) if decimals is None else f"{value:.{decimals}f}"


_DIALOG_KINDS = {
    "csv": (".csv", ("CSV", "*.csv")),
    "msq": (".msq", ("MSQ", "*.msq")),
    "ini": (".ini", ("INI", "*.ini")),
}


def dialog_options(kind: str) -> dict:
    """Options for tkinter file dialogs: each file kind gets its own default extension and filter
    (a save dialog shared by .msq and .csv rows used to append ".msq" to the CSV log)."""
    extension, filetype = _DIALOG_KINDS[kind]
    return {"defaultextension": extension, "filetypes": [filetype, ("Wszystkie pliki", "*.*")]}
