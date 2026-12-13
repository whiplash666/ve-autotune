import itertools
import time
import pytest

from ve_autotune.config import Config
from ve_autotune.gui_controller import DoneMsg, ErrorMsg, LogController, SampleMsg
from ve_autotune.logging_session import LogSession, LogSessionError


class FakeSerial:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeProtocolFixedSamples:
    def __init__(self, samples):
        self._samples = list(samples)

    def read_output_channels(self, channels):
        if self._samples:
            return self._samples.pop(0)
        raise RuntimeError("no more samples")


class FakeProtocolInfiniteSamples:
    def __init__(self):
        self._counter = itertools.count()

    def read_output_channels(self, channels):
        return {"RPMValue": float(next(self._counter))}


def _drain_until(controller, predicate, timeout=2.0):
    collected = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        collected.extend(controller.poll())
        if predicate(collected):
            return collected
        time.sleep(0.005)
    return collected


def test_start_returns_error_without_starting_thread_when_session_prep_fails(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "ve_autotune.gui_controller.prepare_log_session",
        lambda cfg: LogSessionError("bad port"),
    )
    cfg = Config(command="log", port="COM9", log_path=str(tmp_path / "log.csv"), rate_hz=1000.0)
    controller = LogController(cfg)

    result = controller.start()

    assert isinstance(result, LogSessionError)
    assert result.message == "bad port"
    assert controller.poll() == []


def test_log_controller_reports_samples_then_done(monkeypatch, tmp_path):
    fake_session = LogSession(
        serial_conn=FakeSerial(),
        protocol=FakeProtocolFixedSamples([{"RPMValue": 1000.0}, {"RPMValue": 1010.0}]),
        channels={"RPMValue": None},
    )
    monkeypatch.setattr(
        "ve_autotune.gui_controller.prepare_log_session", lambda cfg: fake_session
    )
    cfg = Config(command="log", port="COM3", log_path=str(tmp_path / "log.csv"), rate_hz=1000.0)
    controller = LogController(cfg)

    assert controller.start() is None

    collected = _drain_until(
        controller, lambda msgs: sum(isinstance(m, SampleMsg) for m in msgs) >= 2
    )
    controller.stop()
    collected += _drain_until(controller, lambda msgs: any(isinstance(m, DoneMsg) for m in msgs))

    sample_msgs = [m for m in collected if isinstance(m, SampleMsg)]
    done_msgs = [m for m in collected if isinstance(m, DoneMsg)]
    assert len(sample_msgs) >= 2
    assert sample_msgs[0].row["RPMValue"] == 1000.0
    assert sample_msgs[1].row["RPMValue"] == 1010.0
    assert len(done_msgs) == 1
    assert done_msgs[0].count >= 2
    assert fake_session.serial_conn.closed is True


def test_start_twice_does_not_spawn_a_second_thread(monkeypatch, tmp_path):
    fake_session = LogSession(
        serial_conn=FakeSerial(),
        protocol=FakeProtocolInfiniteSamples(),
        channels={"RPMValue": None},
    )
    calls = []

    def fake_prepare(cfg):
        calls.append(cfg)
        return fake_session

    monkeypatch.setattr("ve_autotune.gui_controller.prepare_log_session", fake_prepare)
    cfg = Config(command="log", port="COM3", log_path=str(tmp_path / "log.csv"), rate_hz=1000.0)
    controller = LogController(cfg)

    assert controller.start() is None
    second_result = controller.start()

    assert len(calls) == 1
    assert isinstance(second_result, LogSessionError)
    assert "already running" in second_result.message

    controller.stop()
    _drain_until(controller, lambda msgs: any(isinstance(m, DoneMsg) for m in msgs))


def test_stop_and_join_returns_true_immediately_when_never_started(tmp_path):
    cfg = Config(command="log", port="COM3", log_path=str(tmp_path / "log.csv"), rate_hz=1000.0)
    controller = LogController(cfg)

    assert controller.stop_and_join(timeout=1.0) is True


def test_stop_and_join_waits_for_background_thread_to_finish_and_flush(monkeypatch, tmp_path):
    # Regression (final review, Important #1): closing the GUI window
    # while logging was running could kill the daemon thread mid-write
    # before its `with open(...)` block ever ran __exit__, losing the
    # buffered tail of the CSV (or the whole file, for a short run).
    # stop_and_join must request stop and actually wait for the thread to
    # finish writing and closing before the caller is allowed to exit.
    log_path = tmp_path / "log.csv"
    fake_session = LogSession(
        serial_conn=FakeSerial(),
        protocol=FakeProtocolInfiniteSamples(),
        channels={"RPMValue": None},
    )
    monkeypatch.setattr(
        "ve_autotune.gui_controller.prepare_log_session", lambda cfg: fake_session
    )
    cfg = Config(command="log", port="COM3", log_path=str(log_path), rate_hz=1000.0)
    controller = LogController(cfg)
    assert controller.start() is None

    _drain_until(controller, lambda msgs: sum(isinstance(m, SampleMsg) for m in msgs) >= 2)

    finished = controller.stop_and_join(timeout=2.0)

    assert finished is True
    assert fake_session.serial_conn.closed is True
    # The background thread's `with open(...)` block must have run its
    # __exit__ (flush + close) before stop_and_join returned, so the file
    # is fully readable here, not mid-write or missing.
    assert log_path.exists()
    with open(log_path) as f:
        rows = f.read().splitlines()
    assert len(rows) >= 2  # header + at least one sample row


def test_log_controller_reports_error_when_run_raises(monkeypatch, tmp_path):
    class FakeProtocolAlwaysRaises:
        def read_output_channels(self, channels):
            raise RuntimeError("boom")

    fake_session = LogSession(
        serial_conn=FakeSerial(),
        protocol=FakeProtocolAlwaysRaises(),
        channels={"RPMValue": None},
    )
    monkeypatch.setattr(
        "ve_autotune.gui_controller.prepare_log_session", lambda cfg: fake_session
    )
    cfg = Config(command="log", port="COM3", log_path=str(tmp_path / "log.csv"), rate_hz=1000.0)
    controller = LogController(cfg)
    controller._max_consecutive_errors = 3

    assert controller.start() is None

    collected = _drain_until(controller, lambda msgs: any(isinstance(m, DoneMsg) for m in msgs))

    assert any(isinstance(m, ErrorMsg) for m in collected)
    assert any(isinstance(m, DoneMsg) for m in collected)


def test_lambda_to_afr_uses_gasoline_stoich_by_default():
    from ve_autotune.gui_controller import lambda_to_afr

    assert lambda_to_afr(1.0) == pytest.approx(14.7)
    assert lambda_to_afr(1.5181) == pytest.approx(22.3, abs=0.05)


def test_format_preview_shows_afr_next_to_lambda():
    from ve_autotune.gui_controller import format_preview_lambda_afr

    assert format_preview_lambda_afr(1.5181) == "1.518  (AFR 22.3)"
    assert format_preview_lambda_afr(0.5003000000000001) == "0.500  (AFR 7.4)"


def test_format_preview_value_rounds_each_channel_for_display():
    from ve_autotune.gui_controller import format_preview_value

    assert format_preview_value("RPMValue", 3501.4) == "3501"
    assert format_preview_value("MAPValue", 101.06666666666666) == "101.1"
    assert format_preview_value("TPSValue", 0.12) == "0.1"
    assert format_preview_value("coolant", 13.530000000000001) == "13.5"
    assert format_preview_value("intake", 13.62) == "13.6"
    assert format_preview_value("VBatt", 12.706) == "12.71"
    assert format_preview_value("lambdaValue", 1.5181) == "1.518  (AFR 22.3)"
    assert format_preview_value("unknownChannel", 1.23456789) == "1.23456789"


def test_dialog_options_use_the_right_extension_per_file_kind():
    from ve_autotune.gui_controller import dialog_options

    assert dialog_options("csv")["defaultextension"] == ".csv"
    assert dialog_options("msq")["defaultextension"] == ".msq"
    assert dialog_options("ini")["defaultextension"] == ".ini"
    assert ("CSV", "*.csv") in dialog_options("csv")["filetypes"]
    assert ("MSQ", "*.msq") in dialog_options("msq")["filetypes"]
    assert dialog_options("msq")["filetypes"][-1] == ("Wszystkie pliki", "*.*")
