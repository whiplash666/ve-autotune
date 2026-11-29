"""Shared setup for a live-logging session, used by both the CLI's
``log`` command and the GUI's ``LogController``.

Extracted from ``cli._cmd_log`` so neither caller re-implements the
port/ini/channel validation or the serial connection handling.
"""

from dataclasses import dataclass

import serial
import serial.tools.list_ports

from ve_autotune.config import Config
from ve_autotune.ini_parser import ChannelDef, parse_output_channels
from ve_autotune.protocol import TSProtocol

# The specific live channels the spec requires for logging (RPM, MAP,
# TPS, lambda, coolant/CLT, intake/IAT, VBatt). Restricting to these
# avoids pulling the full OutputChannels set (hundreds of fields) just to
# read a handful, which both keeps each sample read small and sidesteps
# any fields a particular firmware build might declare oddly.
REQUIRED_CHANNEL_NAMES = {
    "RPMValue",
    "MAPValue",
    "TPSValue",
    "lambdaValue",
    "coolant",
    "intake",
    "VBatt",
}


def list_available_ports() -> list[str]:
    return [p.device for p in serial.tools.list_ports.comports()]


@dataclass
class LogSession:
    serial_conn: serial.Serial
    protocol: TSProtocol
    channels: dict[str, ChannelDef]


@dataclass
class LogSessionError:
    message: str
    # True for the "no --port given, here's what's available" listing,
    # which is informational (and was printed to stdout before the
    # prepare_log_session extraction) rather than a true error (stderr).
    informational: bool = False


def prepare_log_session(cfg: Config) -> LogSession | LogSessionError:
    available = list_available_ports()
    if not cfg.port:
        ports_list = "\n".join(f"  {port}" for port in available)
        return LogSessionError(
            "Available ports:\n" + ports_list + "\nPass --port <PORT> to start logging.",
            informational=True,
        )
    if cfg.port not in available:
        return LogSessionError(
            f"Port {cfg.port!r} is not available. Available ports: {available}"
        )
    if not cfg.ini_path:
        return LogSessionError("Pass --ini <path to mainController.ini> to decode live channels.")

    try:
        with open(cfg.ini_path, encoding="utf-8", errors="ignore") as f:
            ini_text = f.read()
    except OSError as e:
        return LogSessionError(f"Could not read --ini file {cfg.ini_path!r}: {e}")

    all_channels = parse_output_channels(ini_text)
    channels = {name: ch for name, ch in all_channels.items() if name in REQUIRED_CHANNEL_NAMES}
    missing = REQUIRED_CHANNEL_NAMES - channels.keys()
    if missing:
        return LogSessionError(f"--ini file is missing required channel(s): {sorted(missing)}")

    try:
        serial_conn = serial.Serial(cfg.port, cfg.baud, timeout=1)
    except serial.SerialException as e:
        return LogSessionError(f"Could not open {cfg.port!r}: {e}")

    protocol = TSProtocol(serial_conn)
    return LogSession(serial_conn=serial_conn, protocol=protocol, channels=channels)
