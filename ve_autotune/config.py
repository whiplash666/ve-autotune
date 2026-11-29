import argparse
from dataclasses import dataclass


@dataclass
class Config:
    port: str = ""
    baud: int = 115200
    rate_hz: float = 20.0
    coverage_min: int = 3
    smoothing_pct: float = 15.0
    lambda_lag_ms: float = 0.0
    lambda_min: float = 0.65
    lambda_max: float = 1.3
    max_drpm_dt: float = 2000.0
    max_dtps_dt: float = 50.0
    max_change_pct: float = 25.0
    update_lambda_targets: bool = False
    command: str = ""
    ini_path: str = ""
    log_path: str = ""
    in_msq: str = ""
    out_msq: str = ""


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--rate-hz", type=float, default=20.0, dest="rate_hz")
    parser.add_argument("--coverage-min", type=int, default=3, dest="coverage_min")
    parser.add_argument("--smoothing-pct", type=float, default=15.0, dest="smoothing_pct")
    parser.add_argument("--lambda-lag-ms", type=float, default=0.0, dest="lambda_lag_ms")
    parser.add_argument("--lambda-min", type=float, default=0.65, dest="lambda_min")
    parser.add_argument("--lambda-max", type=float, default=1.3, dest="lambda_max")
    parser.add_argument("--max-drpm-dt", type=float, default=2000.0, dest="max_drpm_dt")
    parser.add_argument("--max-dtps-dt", type=float, default=50.0, dest="max_dtps_dt")


def parse_args(argv: list[str]) -> Config:
    parser = argparse.ArgumentParser(prog="ve-autotune")
    subparsers = parser.add_subparsers(dest="command", required=True)

    log_parser = subparsers.add_parser("log")
    # --port is optional: omitting it means "list available ports and
    # exit" (Review Focus #1), handled in cli._cmd_log.
    log_parser.add_argument("--port", required=False, default="")
    log_parser.add_argument("--baud", type=int, default=115200)
    log_parser.add_argument("--ini", dest="ini_path", default="")
    log_parser.add_argument("--out", dest="log_path", default="log.csv")
    _add_common_args(log_parser)

    tune_parser = subparsers.add_parser("tune")
    tune_parser.add_argument("--port", required=False, default="")
    tune_parser.add_argument("--baud", type=int, default=115200)
    tune_parser.add_argument("--log", dest="log_path", default="")
    tune_parser.add_argument("--in-msq", dest="in_msq", default="")
    tune_parser.add_argument("--out-msq", dest="out_msq", default="")
    tune_parser.add_argument("--max-change-pct", type=float, default=25.0, dest="max_change_pct")
    tune_parser.add_argument(
        "--update-lambda-targets",
        action="store_true",
        default=False,
        dest="update_lambda_targets",
    )
    _add_common_args(tune_parser)

    ns = parser.parse_args(argv)
    return Config(
        port=ns.port,
        baud=ns.baud,
        rate_hz=ns.rate_hz,
        coverage_min=ns.coverage_min,
        smoothing_pct=ns.smoothing_pct,
        lambda_lag_ms=ns.lambda_lag_ms,
        lambda_min=ns.lambda_min,
        lambda_max=ns.lambda_max,
        max_drpm_dt=ns.max_drpm_dt,
        max_dtps_dt=ns.max_dtps_dt,
        max_change_pct=getattr(ns, "max_change_pct", 25.0),
        update_lambda_targets=getattr(ns, "update_lambda_targets", False),
        command=ns.command,
        ini_path=getattr(ns, "ini_path", ""),
        log_path=getattr(ns, "log_path", ""),
        in_msq=getattr(ns, "in_msq", ""),
        out_msq=getattr(ns, "out_msq", ""),
    )
