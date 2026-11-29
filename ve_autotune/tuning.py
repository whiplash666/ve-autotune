"""Core VE/AFR tuning computation, extracted from ``cli._cmd_tune`` so
both the CLI and the GUI can call it directly and get back structured
data instead of printed text and an exit code.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy
import pandas as pd

from ve_autotune.autotune import compute_correction
from ve_autotune.config import Config
from ve_autotune.filters import plausible_lambda_mask, shift_lambda, steady_state_mask
from ve_autotune.msq import MsqTune

OVERALL_COVERAGE_FRACTION_MIN = 0.10


def _correct_table(
    tune: MsqTune,
    log_df: pd.DataFrame,
    table_name: str,
    target_lookup,
    coverage_min: int,
    smoothing_pct: float,
    *,
    mode: str = "multiplicative",
    value_transform=lambda x: x,
):
    # .msq stores tables as [load_idx][rpm_idx] (TunerStudio convention:
    # cols=RPM axis, rows=Load axis); compute_correction expects
    # [rpm_idx][load_idx], so transpose in and back out.
    old_values, rpm_bins, load_bins = tune.get_table(table_name)
    old_values_rpm_major = old_values.T
    new_values_rpm_major, reports = compute_correction(
        log_df,
        rpm_bins,
        load_bins,
        old_values_rpm_major,
        target_lookup,
        coverage_min,
        smoothing_pct,
        mode=mode,
        value_transform=value_transform,
    )
    tune.set_table(table_name, new_values_rpm_major.T)
    return reports


def _max_change_pct(all_reports) -> tuple[float, object | None]:
    """Largest |new - old| / |old| * 100 among updated cells, and the
    CellReport responsible for it (or 0.0, None if nothing was updated)."""
    worst_pct = 0.0
    worst_report = None
    for r in all_reports:
        if not r.updated or r.old_value == 0:
            continue
        change_pct = abs(r.new_value - r.old_value) / abs(r.old_value) * 100
        if change_pct > worst_pct:
            worst_pct = change_pct
            worst_report = r
    return worst_pct, worst_report


@dataclass
class TuneResult:
    success: bool
    report_text: str
    report_path: str
    # Short, single-line form of the failure reason, for a terminal or a
    # dialog title -- report_text can be a full multi-line report (the
    # coverage/safety-rail refusal case) that's fine in a text box but
    # unreadable as a "Refusing to write X: ..." one-liner.
    error: str = ""


def _error_result(message: str) -> TuneResult:
    return TuneResult(success=False, report_text=message, report_path="", error=message)


def run_tune(cfg: Config) -> TuneResult:
    if not cfg.log_path or not cfg.in_msq or not cfg.out_msq:
        return _error_result("--log, --in-msq and --out-msq are all required.")
    if Path(cfg.out_msq) == Path(cfg.in_msq):
        return _error_result("--out-msq must not be the same file as --in-msq.")

    try:
        log_df = pd.read_csv(cfg.log_path)
    except Exception as e:
        return _error_result(f"Could not read --log file {cfg.log_path!r}: {e}")

    try:
        tune = MsqTune(cfg.in_msq)
    except Exception as e:
        return _error_result(f"Could not read --in-msq file {cfg.in_msq!r}: {e}")

    try:
        return _run_tune_with(cfg, log_df, tune)
    except Exception as e:
        return _error_result(
            f"Could not compute VE/AFR correction from {cfg.log_path!r} "
            f"against {cfg.in_msq!r}: {e}"
        )


def _run_tune_with(cfg: Config, log_df: pd.DataFrame, tune: MsqTune) -> TuneResult:
    steady_mask = steady_state_mask(log_df, cfg.max_drpm_dt, cfg.max_dtps_dt)
    shifted_df = shift_lambda(log_df, cfg.lambda_lag_ms)
    plausible_mask = plausible_lambda_mask(shifted_df, cfg.lambda_min, cfg.lambda_max)
    filtered = shifted_df[steady_mask & plausible_mask].reset_index(drop=True)

    lambda_values, lambda_rpm_bins, lambda_load_bins = tune.get_table("lambdaTable")

    # lambdaTable (and therefore its target values) can be stored either in
    # lambda units or in AFR units, per this tune's own useLambdaOnInterface
    # setting -- but measured `lambdaValue` from the ECU is always lambda.
    # Mixing the two up silently corrupts every correction, so convert
    # explicitly both ways rather than assuming the table's units.
    lambda_mode = tune.get_lambda_mode()
    stoich = tune.get_stoich_ratio()

    def to_lambda(stored_value: float) -> float:
        return stored_value if lambda_mode else stored_value / stoich

    def from_lambda(lambda_value: float) -> float:
        return lambda_value if lambda_mode else lambda_value * stoich

    def ve_target_lookup(rpm: float, load: float) -> float:
        rpm_idx = int(numpy.argmin(numpy.abs(lambda_rpm_bins - rpm)))
        load_idx = int(numpy.argmin(numpy.abs(lambda_load_bins - load)))
        return to_lambda(lambda_values[load_idx, rpm_idx])

    ve_reports = _correct_table(
        tune, filtered, "veTable", ve_target_lookup, cfg.coverage_min, cfg.smoothing_pct
    )
    # lambdaTable's own correction writes the achieved mixture back as the
    # new target (per the approved design), not a multiplicative scale of
    # the old target -- so it uses "direct" mode: new_value =
    # from_lambda(measured), ignoring the old value and target entirely.
    #
    # This is opt-in (--update-lambda-targets, default off): doing it in
    # the same pass as the veTable correction means the new lambdaTable
    # locks in whatever mixture was actually achieved under the OLD
    # (pre-correction) VE table, which may not be the AFR curve the user
    # actually wants -- it's a real design question (not a bug) that only
    # the user can settle, so the safer default is to leave their existing
    # targets alone and only correct VE.
    lambda_reports: list = []
    if cfg.update_lambda_targets:
        lambda_reports = _correct_table(
            tune,
            filtered,
            "lambdaTable",
            lambda rpm, load: 1.0,  # unused in direct mode
            cfg.coverage_min,
            cfg.smoothing_pct,
            mode="direct",
            value_transform=from_lambda,
        )

    all_reports = ve_reports + lambda_reports
    total_cells = len(all_reports)
    qualifying = sum(1 for r in all_reports if r.updated)
    fraction = (qualifying / total_cells) if total_cells else 0.0
    worst_pct, worst_report = _max_change_pct(all_reports)
    closed_loop_enabled = tune.get_closed_loop_enabled()

    refuse_reason = None
    if fraction < OVERALL_COVERAGE_FRACTION_MIN:
        refuse_reason = (
            f"only {fraction * 100:.1f}% of cells had enough coverage "
            f"(need >= {OVERALL_COVERAGE_FRACTION_MIN * 100:.0f}%)"
        )
    elif worst_pct > cfg.max_change_pct:
        refuse_reason = (
            f"largest single-cell change is {worst_pct:.1f}% "
            f"(rpm_bin={worst_report.rpm_bin} load_bin={worst_report.load_bin}: "
            f"{worst_report.old_value:.2f} -> {worst_report.new_value:.2f}), "
            f"which exceeds the safety limit of {cfg.max_change_pct:.1f}%. "
            "This usually means the log doesn't match this tune, or "
            "something is wrong upstream -- check the log before raising "
            "--max-change-pct."
        )

    report_lines: list[str] = []
    if refuse_reason:
        report_lines.append(f"NOT WRITTEN: {refuse_reason}\n")
    if closed_loop_enabled:
        report_lines.append(
            "WARNING: fuelClosedLoopCorrectionEnabled looks ENABLED in "
            "the input tune. This tool assumes closed-loop fuel "
            "correction was disabled during the dyno session; results "
            "may be unreliable if it wasn't.\n"
        )
    report_lines.append(f"Coverage: {qualifying}/{total_cells} cells updated ({fraction * 100:.1f}%)\n")
    if not cfg.update_lambda_targets:
        report_lines.append(
            "lambdaTable was NOT touched (pass --update-lambda-targets "
            "to also write achieved mixtures back as new targets).\n"
        )
    for label, reports in (("veTable", ve_reports), ("lambdaTable", lambda_reports)):
        if not reports:
            continue
        report_lines.append(f"== {label} ==")
        for r in reports:
            report_lines.append(
                f"  rpm_bin={r.rpm_bin} load_bin={r.load_bin} samples={r.samples:.2f} "
                f"old={r.old_value:.2f} new={r.new_value:.2f} updated={r.updated}"
            )

    report_text = "\n".join(report_lines) + "\n"
    report_path = cfg.out_msq + ".report.txt"
    with open(report_path, "w") as f:
        f.write(report_text)

    if refuse_reason:
        return TuneResult(
            success=False, report_text=report_text, report_path=report_path, error=refuse_reason
        )

    tune.save(cfg.out_msq)
    return TuneResult(success=True, report_text=report_text, report_path=report_path)
