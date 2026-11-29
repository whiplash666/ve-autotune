import csv
import logging
import time
from typing import Callable

from ve_autotune.config import Config
from ve_autotune.ini_parser import ChannelDef

logger = logging.getLogger(__name__)

DEFAULT_MAX_CONSECUTIVE_ERRORS = 50


class TooManyConsecutiveErrors(Exception):
    """Raised when every recent sample has failed to decode.

    This means the serial/frame assumptions are almost certainly wrong for
    this hardware (or the connection has dropped) -- looping forever and
    writing only warnings would silently produce a useless, near-empty
    log, which is worse than stopping loudly.
    """


class LiveLogger:
    def __init__(
        self,
        protocol,
        channels: dict[str, ChannelDef],
        config: Config,
        max_consecutive_errors: int = DEFAULT_MAX_CONSECUTIVE_ERRORS,
    ):
        self._protocol = protocol
        self._channels = channels
        self._config = config
        self._max_consecutive_errors = max_consecutive_errors
        self.last_count = 0

    def run(
        self,
        out_path: str,
        stop_event,
        clock=time.monotonic,
        sleep=time.sleep,
        on_sample: Callable[[dict], None] | None = None,
    ) -> int:
        interval = 1.0 / self._config.rate_hz
        count = 0
        consecutive_errors = 0
        self.last_count = 0
        fieldnames = ["timestamp"] + list(self._channels.keys())
        with open(out_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            while not stop_event.is_set():
                timestamp = clock()
                try:
                    sample = self._protocol.read_output_channels(self._channels)
                except Exception as e:
                    # Any decode failure -- a dropped/corrupt frame
                    # (FrameError) or a per-channel decode error from an
                    # ini/firmware mismatch (struct.error and friends) --
                    # must skip this sample and keep logging, not crash
                    # the whole session (Review Focus #2).
                    consecutive_errors += 1
                    self.last_count = count
                    logger.warning(
                        "error reading sample (%d consecutive), skipping: %s",
                        consecutive_errors,
                        e,
                    )
                    if consecutive_errors >= self._max_consecutive_errors:
                        raise TooManyConsecutiveErrors(
                            f"{consecutive_errors} consecutive sample errors; "
                            "last error: " + str(e)
                        ) from e
                    sleep(interval)
                    continue
                consecutive_errors = 0
                row = {"timestamp": timestamp, **sample}
                writer.writerow(row)
                if on_sample is not None:
                    # Let an on_sample exception propagate: it means the
                    # GUI's own callback is broken, which is a bug worth
                    # surfacing loudly, not something to swallow alongside
                    # the decode-error handling above.
                    on_sample(row)
                count += 1
                self.last_count = count
                sleep(interval)
        self.last_count = count
        return count
