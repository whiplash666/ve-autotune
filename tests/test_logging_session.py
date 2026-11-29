from pathlib import Path

import pytest
import serial

from ve_autotune.config import Config
from ve_autotune.logging_session import LogSession, LogSessionError, prepare_log_session

FIXTURE_INI = Path(__file__).parent.joinpath("fixtures/sample_output_channels.ini")

INI_MISSING_VBATT = """
[OutputChannels]

RPMValue = scalar, U16, 4, "RPM", 1, 0
MAPValue = scalar, U16, 30, "kPa", 0.03333333333333333, 0
TPSValue = scalar, S16, 22, "%", 0.01, 0
lambdaValue = scalar, U16, 34, "", 1.0E-4, 0
coolant = scalar, S16, 14, "deg C", 0.01, 0
intake = scalar, S16, 16, "deg C", 0.01, 0
"""


def test_prepare_log_session_returns_error_for_unavailable_port(monkeypatch):
    monkeypatch.setattr(
        "ve_autotune.logging_session.list_available_ports", lambda: ["COM1"]
    )
    cfg = Config(command="log", port="COM9", ini_path=str(FIXTURE_INI))

    result = prepare_log_session(cfg)

    assert isinstance(result, LogSessionError)
    assert "COM9" in result.message


def test_prepare_log_session_returns_error_for_missing_ini(monkeypatch):
    monkeypatch.setattr(
        "ve_autotune.logging_session.list_available_ports", lambda: ["COM3"]
    )
    cfg = Config(command="log", port="COM3", ini_path="")

    result = prepare_log_session(cfg)

    assert isinstance(result, LogSessionError)
    assert "--ini" in result.message


def test_prepare_log_session_returns_error_for_missing_channel(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "ve_autotune.logging_session.list_available_ports", lambda: ["COM3"]
    )
    bad_ini = tmp_path / "bad.ini"
    bad_ini.write_text(INI_MISSING_VBATT)
    cfg = Config(command="log", port="COM3", ini_path=str(bad_ini))

    result = prepare_log_session(cfg)

    assert isinstance(result, LogSessionError)
    assert "VBatt" in result.message


def test_prepare_log_session_returns_error_for_serial_exception(monkeypatch):
    monkeypatch.setattr(
        "ve_autotune.logging_session.list_available_ports", lambda: ["COM3"]
    )

    def raise_serial_exception(*args, **kwargs):
        raise serial.SerialException("port busy")

    monkeypatch.setattr("ve_autotune.logging_session.serial.Serial", raise_serial_exception)
    cfg = Config(command="log", port="COM3", ini_path=str(FIXTURE_INI))

    result = prepare_log_session(cfg)

    assert isinstance(result, LogSessionError)
    assert "COM3" in result.message
    assert "port busy" in result.message


def test_prepare_log_session_returns_session_on_success(monkeypatch):
    monkeypatch.setattr(
        "ve_autotune.logging_session.list_available_ports", lambda: ["COM3"]
    )

    class FakeSerial:
        def __init__(self, port, baud, timeout=1):
            self.port = port

    monkeypatch.setattr("ve_autotune.logging_session.serial.Serial", FakeSerial)
    cfg = Config(command="log", port="COM3", baud=115200, ini_path=str(FIXTURE_INI))

    result = prepare_log_session(cfg)

    assert isinstance(result, LogSession)
    assert set(result.channels.keys()) == {
        "RPMValue",
        "MAPValue",
        "TPSValue",
        "lambdaValue",
        "coolant",
        "intake",
        "VBatt",
    }
    assert result.serial_conn.port == "COM3"
    assert result.protocol is not None
