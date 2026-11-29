import sys
import threading

from ve_autotune.config import Config, parse_args
from ve_autotune.logger import LiveLogger, TooManyConsecutiveErrors
from ve_autotune.logging_session import LogSessionError, list_available_ports, prepare_log_session
from ve_autotune.tuning import run_tune


def _cmd_log(cfg: Config) -> int:
    session = prepare_log_session(cfg)
    if isinstance(session, LogSessionError):
        print(session.message, file=sys.stdout if session.informational else sys.stderr)
        return 1

    try:
        live_logger = LiveLogger(session.protocol, session.channels, cfg)
        stop_event = threading.Event()
        try:
            count = live_logger.run(cfg.log_path, stop_event)
        except KeyboardInterrupt:
            stop_event.set()
            count = live_logger.last_count
        except TooManyConsecutiveErrors as e:
            print(f"Aborting: {e}", file=sys.stderr)
            count = live_logger.last_count
    finally:
        session.serial_conn.close()

    print(f"Logged {count} samples to {cfg.log_path}")
    return 0 if count > 0 else 1


def _cmd_tune(cfg: Config) -> int:
    result = run_tune(cfg)
    if not result.success:
        if result.report_path:
            # Full report (coverage/safety-rail refusal): short reason on
            # stderr, pointer to the report file for the detail.
            print(f"Refusing to write {cfg.out_msq}: {result.error}", file=sys.stderr)
            print(f"See {result.report_path}.", file=sys.stderr)
        else:
            # Never got far enough to write a report at all (bad paths,
            # unreadable log/msq) -- just the one-line reason.
            print(result.error, file=sys.stderr)
        return 1

    print(f"Wrote {cfg.out_msq} and {result.report_path}")
    return 0


def main(argv: list[str]) -> int:
    cfg = parse_args(argv)
    if cfg.command == "log":
        return _cmd_log(cfg)
    if cfg.command == "tune":
        return _cmd_tune(cfg)
    print(f"Unknown command: {cfg.command}", file=sys.stderr)
    return 1


def main_entry() -> None:
    raise SystemExit(main(sys.argv[1:]))
