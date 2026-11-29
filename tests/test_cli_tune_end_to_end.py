import csv
import shutil
from pathlib import Path

import numpy
import pandas
import pytest

from ve_autotune.cli import main

FIXTURE_MSQ = Path(__file__).parent.joinpath("fixtures/sample_tune.msq")


def write_synthetic_log(tmp_path, n_rows: int, well_covered: bool) -> Path:
    path = tmp_path / "log.csv"
    rows = []
    if well_covered:
        # Sweep exactly on the fixture's own veTable RPM bins (so each
        # sample lands with full bilinear weight on one grid cell, not
        # split thinly across neighbors) crossed with a handful of load
        # points, with enough repeats per point to clear the *weighted*
        # coverage gate (Global Constraints: >= coverage_min weighted
        # samples, not raw row count -- see autotune.compute_correction).
        from ve_autotune.msq import MsqTune

        tune = MsqTune(str(FIXTURE_MSQ))
        _, rpm_bins, load_bins = tune.get_table("veTable")
        repeat = max(10, n_rows // (len(rpm_bins) * 4))
        idx = 0
        for rpm in rpm_bins:
            for load in load_bins[::4]:  # every 4th load bin: 4 load points
                for _ in range(repeat):
                    rows.append(
                        {
                            "timestamp": idx * 0.05,
                            "RPMValue": float(rpm),
                            "MAPValue": float(load),
                            "TPSValue": 80.0,
                            "lambdaValue": 1.0,
                        }
                    )
                    idx += 1
    else:
        for i in range(n_rows):
            rows.append(
                {
                    "timestamp": i * 0.05,
                    "RPMValue": 2000 + i * 500,
                    "MAPValue": 40 + i * 10,
                    "TPSValue": 80.0,
                    "lambdaValue": 1.0,
                }
            )

    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["timestamp", "RPMValue", "MAPValue", "TPSValue", "lambdaValue"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def copy_fixture_msq(tmp_path) -> Path:
    dest = tmp_path / "in.msq"
    shutil.copy(FIXTURE_MSQ, dest)
    return dest


def test_tune_command_end_to_end(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=200, well_covered=True)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc == 0
    assert output_msq.exists()
    assert Path(str(output_msq) + ".report.txt").exists()


def test_tune_command_refuses_on_near_zero_coverage(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=3, well_covered=False)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc != 0
    assert not output_msq.exists()
    # Review Focus: the refusal reason must be plainly stated in the
    # report, not just on stderr -- Mariusz reads the report file, not the
    # terminal, after a dyno session.
    report_text = Path(str(output_msq) + ".report.txt").read_text()
    assert "NOT WRITTEN" in report_text.upper() or "NOT WRIT" in report_text.upper()


def test_tune_command_refuses_to_write_an_implausibly_large_ve_change(tmp_path):
    # Safety rail: a wildly wrong correction (e.g. from a unit-conversion
    # bug, a bad log, or a corrupted tune) must never be silently written
    # as if it were a normal correction. Log a mixture far enough off any
    # plausible AFR/lambda target that every touched cell would change by
    # far more than a sane VE correction ever should.
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"
    log_csv = tmp_path / "log.csv"
    with open(log_csv, "w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["timestamp", "RPMValue", "MAPValue", "TPSValue", "lambdaValue"]
        )
        writer.writeheader()
        for i in range(20):
            writer.writerow(
                {
                    "timestamp": i * 0.05,
                    "RPMValue": 3000,
                    "MAPValue": 36,
                    "TPSValue": 80.0,
                    "lambdaValue": 0.05,  # absurdly, implausibly rich
                }
            )

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc != 0
    assert not output_msq.exists()


def test_tune_leaves_lambda_table_untouched_by_default(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=200, well_covered=True)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"
    from ve_autotune.msq import MsqTune

    before = MsqTune(str(input_msq))
    lam_before, _, _ = before.get_table("lambdaTable")

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc == 0
    after = MsqTune(str(output_msq))
    lam_after, _, _ = after.get_table("lambdaTable")
    assert (lam_before == lam_after).all()
    report_text = Path(str(output_msq) + ".report.txt").read_text()
    assert "NOT touched" in report_text


def test_tune_updates_lambda_table_when_flag_passed(tmp_path):
    log_csv = write_synthetic_log(tmp_path, n_rows=200, well_covered=True)
    # The default-fixture sweep logs lambdaValue=1.0, which happens to
    # equal several of the fixture's existing AFR targets exactly (14.7 /
    # 14.7 = 1.0) -- use an off-target mixture so a real change is visible.
    df = pandas.read_csv(log_csv)
    df["lambdaValue"] = 0.9
    df.to_csv(log_csv, index=False)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"
    from ve_autotune.msq import MsqTune

    before = MsqTune(str(input_msq))
    lam_before, _, _ = before.get_table("lambdaTable")

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
            "--update-lambda-targets",
        ]
    )

    assert rc == 0
    after = MsqTune(str(output_msq))
    lam_after, _, _ = after.get_table("lambdaTable")
    assert not (lam_before == lam_after).all()


def test_tune_command_missing_required_args_prints_short_message(capsys):
    rc = main(["tune"])

    assert rc != 0
    err = capsys.readouterr().err
    # Regression: the refactor briefly wrapped this in a "Refusing to
    # write <out_msq>: ..." frame even when out_msq was never set,
    # producing "Refusing to write : --log, ... are all required."
    assert err.strip() == "--log, --in-msq and --out-msq are all required."


def test_tune_command_refusal_prints_short_reason_not_whole_report(tmp_path, capsys):
    log_csv = write_synthetic_log(tmp_path, n_rows=3, well_covered=False)
    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc != 0
    err = capsys.readouterr().err
    # Regression: the refactor printed the ENTIRE multi-line report (one
    # line per table cell) to stderr instead of the short refusal reason
    # -- must stay a short, one-line-per-message summary like before.
    assert err.startswith(f"Refusing to write {output_msq}: ")
    assert "cells had enough coverage" in err
    assert "rpm_bin=" not in err
    assert len(err.splitlines()) <= 3


def test_log_command_without_port_lists_available_ports_on_stdout(monkeypatch, capsys):
    # Regression: this used to be printed to stdout (so a script could
    # pipe/parse it); the refactor moved it to stderr along with every
    # other LogSessionError.
    monkeypatch.setattr("ve_autotune.logging_session.list_available_ports", lambda: ["COM3"])
    rc = main(["log"])

    assert rc != 0
    out = capsys.readouterr()
    assert "COM3" in out.out
    assert "Pass --port" in out.out
    assert out.err == ""


def test_log_command_rejects_unavailable_port(monkeypatch):
    # list_available_ports moved into ve_autotune.logging_session as part
    # of the prepare_log_session extraction -- that's the call
    # cli._cmd_log now goes through, so that's what must be patched for
    # this test to actually exercise "port not in the available list"
    # rather than relying on this sandbox happening to have no real ports.
    monkeypatch.setattr("ve_autotune.logging_session.list_available_ports", lambda: ["COM3"])
    rc = main(["log", "--port", "COM9"])
    assert rc != 0


def test_tune_leaves_ve_unchanged_when_measured_matches_afr_target(tmp_path):
    # Regression test for a real bug: the fixture's lambdaTable (and the
    # user's real tune) stores targets in AFR units (useLambdaOnInterface
    # = "AFR", stoichRatioPrimary = 14.7), but measured `lambdaValue` from
    # the ECU is always in lambda units. Logging exactly the AFR target
    # (converted to lambda) at a given cell must leave veTable's
    # corresponding cell unchanged -- if the target were used in raw AFR
    # units without converting to lambda, the correction would divide by
    # ~10-15 and the cell would collapse to a small fraction of itself.
    from ve_autotune.msq import MsqTune

    input_msq = copy_fixture_msq(tmp_path)
    output_msq = tmp_path / "out.msq"

    tune = MsqTune(str(input_msq))
    ve_values, rpm_bins, load_bins = tune.get_table("veTable")
    lambda_values, lambda_rpm_bins, lambda_load_bins = tune.get_table("lambdaTable")
    stoich = tune.get_stoich_ratio()
    rpm, load = float(rpm_bins[0]), float(load_bins[0])
    old_ve = float(ve_values[0][0])
    rli = int(numpy.argmin(numpy.abs(lambda_rpm_bins - rpm)))
    lli = int(numpy.argmin(numpy.abs(lambda_load_bins - load)))
    target_afr = float(lambda_values[lli][rli])
    target_lambda = target_afr / stoich  # table is in AFR units per the fixture

    # Build a broadly-covering sweep (so the overall-coverage gate passes),
    # then override the one point under test to log exactly target_lambda.
    log_csv = write_synthetic_log(tmp_path, n_rows=200, well_covered=True)
    df = pandas.read_csv(log_csv)
    extra = pandas.DataFrame(
        [
            {
                "timestamp": 9999 + i,
                "RPMValue": rpm,
                "MAPValue": load,
                "TPSValue": 80.0,
                "lambdaValue": target_lambda,
            }
            for i in range(10)
        ]
    )
    pandas.concat([df, extra], ignore_index=True).to_csv(log_csv, index=False)

    rc = main(
        [
            "tune",
            "--log",
            str(log_csv),
            "--in-msq",
            str(input_msq),
            "--out-msq",
            str(output_msq),
        ]
    )

    assert rc == 0
    out_tune = MsqTune(str(output_msq))
    new_ve_values, _, _ = out_tune.get_table("veTable")
    assert new_ve_values[0][0] == pytest.approx(old_ve, rel=0.02)
