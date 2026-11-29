import csv
import struct
import threading

import pytest

from ve_autotune.config import Config
from ve_autotune.ini_parser import ChannelDef
from ve_autotune.logger import LiveLogger, TooManyConsecutiveErrors
from ve_autotune.protocol import FrameError


class FakeProtocolThatReturnsFixedSamples:
    def __init__(self, samples):
        self._samples = list(samples)

    def read_output_channels(self, channels):
        return self._samples.pop(0)


class FakeProtocolThatRaisesOnce:
    def __init__(self, samples):
        self._samples = list(samples)
        self._raised = False

    def read_output_channels(self, channels):
        if not self._raised:
            self._raised = True
            raise FrameError("simulated dropped byte")
        return self._samples.pop(0)


def _make_stepper(stop_event, stop_after: int):
    calls = []

    def fake_sleep(seconds):
        calls.append(seconds)
        if len(calls) >= stop_after:
            stop_event.set()

    return fake_sleep


def test_run_writes_expected_rows(tmp_path):
    protocol = FakeProtocolThatReturnsFixedSamples(
        [{"RPMValue": 1000.0}, {"RPMValue": 1010.0}]
    )
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    times = iter([0.0, 0.05])

    def fake_clock():
        return next(times)

    fake_sleep = _make_stepper(stop_event, stop_after=2)

    count = logger.run(str(tmp_path / "log.csv"), stop_event, clock=fake_clock, sleep=fake_sleep)

    assert count == 2
    rows = list(csv.DictReader(open(tmp_path / "log.csv")))
    assert rows[0]["RPMValue"] == "1000.0"
    assert rows[1]["RPMValue"] == "1010.0"


def test_run_skips_sample_on_frame_error(tmp_path):
    protocol = FakeProtocolThatRaisesOnce([{"RPMValue": 2000.0}])
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    times = iter([0.0, 0.05])

    def fake_clock():
        return next(times)

    fake_sleep = _make_stepper(stop_event, stop_after=2)

    count = logger.run(str(tmp_path / "log.csv"), stop_event, clock=fake_clock, sleep=fake_sleep)

    assert count == 1
    rows = list(csv.DictReader(open(tmp_path / "log.csv")))
    assert rows[0]["RPMValue"] == "2000.0"


class FakeProtocolThatAlwaysRaisesNonFrameError:
    def read_output_channels(self, channels):
        raise struct.error("unpack_from requires a buffer of at least 4 bytes")


def test_run_skips_sample_on_non_frame_decode_error(tmp_path):
    # Review Focus #2 ("any non-FrameError decode failure ... kills the
    # session") in the general form: a per-channel struct.error (e.g. from
    # an ini/firmware mismatch on one field) must be treated the same as a
    # FrameError -- skip the sample and keep going -- not propagate and
    # crash the whole logging session.
    protocol = FakeProtocolThatAlwaysRaisesNonFrameError()
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    fake_sleep = _make_stepper(stop_event, stop_after=5)

    count = logger.run(
        str(tmp_path / "log.csv"), stop_event, clock=lambda: 0.0, sleep=fake_sleep
    )

    assert count == 0


class FakeProtocolThatAlwaysRaisesFrameError:
    def read_output_channels(self, channels):
        raise FrameError("simulated persistent dropped bytes")


def test_run_aborts_after_too_many_consecutive_errors(tmp_path):
    # If every sample is failing (e.g. the frame format assumption is
    # simply wrong for this hardware), looping forever and writing only
    # warnings -- producing a header-only CSV with no indication anything
    # is wrong -- is exactly the "hang silently" failure mode Review
    # Focus #1/#2 warn against. The session must give up loudly after a
    # bounded number of consecutive failures.
    protocol = FakeProtocolThatAlwaysRaisesFrameError()
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg, max_consecutive_errors=5)

    def fake_sleep(seconds):
        pass  # never set stop_event -- only the error limit should end this

    with pytest.raises(TooManyConsecutiveErrors):
        logger.run(str(tmp_path / "log.csv"), stop_event, clock=lambda: 0.0, sleep=fake_sleep)


def test_on_sample_called_once_per_successful_sample(tmp_path):
    protocol = FakeProtocolThatReturnsFixedSamples(
        [{"RPMValue": 1000.0}, {"RPMValue": 1010.0}]
    )
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    times = iter([0.0, 0.05])

    def fake_clock():
        return next(times)

    fake_sleep = _make_stepper(stop_event, stop_after=2)
    received = []

    count = logger.run(
        str(tmp_path / "log.csv"),
        stop_event,
        clock=fake_clock,
        sleep=fake_sleep,
        on_sample=lambda row: received.append(row),
    )

    assert count == 2
    assert [r["RPMValue"] for r in received] == [1000.0, 1010.0]
    assert received[0]["timestamp"] == 0.0


def test_on_sample_not_called_for_failed_sample(tmp_path):
    # The raising call is skipped entirely (FrameError path); on_sample
    # must only see the one sample that actually got decoded and written.
    protocol = FakeProtocolThatRaisesOnce([{"RPMValue": 2000.0}])
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    times = iter([0.0, 0.05])
    fake_sleep = _make_stepper(stop_event, stop_after=2)
    received = []

    logger.run(
        str(tmp_path / "log.csv"),
        stop_event,
        clock=lambda: next(times),
        sleep=fake_sleep,
        on_sample=lambda row: received.append(row),
    )

    assert len(received) == 1
    assert received[0]["RPMValue"] == 2000.0


def test_on_sample_exception_propagates_and_stops_the_run(tmp_path):
    protocol = FakeProtocolThatReturnsFixedSamples([{"RPMValue": 1000.0}])
    channels = {"RPMValue": ChannelDef("RPMValue", "U16", 4, 1.0)}
    cfg = Config(port="COM3", rate_hz=20.0)
    stop_event = threading.Event()
    logger = LiveLogger(protocol, channels, cfg)

    def boom(row):
        raise ValueError("gui callback bug")

    with pytest.raises(ValueError, match="gui callback bug"):
        logger.run(
            str(tmp_path / "log.csv"),
            stop_event,
            clock=lambda: 0.0,
            sleep=lambda s: None,
            on_sample=boom,
        )
