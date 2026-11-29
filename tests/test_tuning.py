import csv
import shutil
from pathlib import Path

from ve_autotune.config import Config
from ve_autotune.msq import MsqTune
from ve_autotune.tuning import TuneResult, run_tune

FIXTURE_MSQ = Path(__file__).parent.joinpath("fixtures/sample_tune.msq")


def copy_fixture_msq(tmp_path) -> Path:
    dest = tmp_path / "input.msq"
    shutil.copy(FIXTURE_MSQ, dest)
    return dest


def write_well_covered_log(tmp_path) -> Path:
    path = tmp_path / "log.csv"
    tune = MsqTune(str(FIXTURE_MSQ))
    _, rpm_bins, load_bins = tune.get_table("veTable")
    rows = []
    idx = 0
    for rpm in rpm_bins:
        for load in load_bins[::4]:
            for _ in range(10):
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
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["timestamp", "RPMValue", "MAPValue", "TPSValue", "lambdaValue"]
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def test_run_tune_returns_error_result_for_missing_log_file(tmp_path):
    cfg = Config(
        command="tune",
        log_path=str(tmp_path / "missing.csv"),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert isinstance(result, TuneResult)
    assert result.success is False
    assert "missing.csv" in result.report_text
    assert result.report_path == ""
    assert not Path(cfg.out_msq).exists()


def test_run_tune_returns_error_result_for_unparseable_msq(tmp_path):
    bad_msq = tmp_path / "bad.msq"
    bad_msq.write_text("this is not xml {{{")
    cfg = Config(
        command="tune",
        log_path=str(write_well_covered_log(tmp_path)),
        in_msq=str(bad_msq),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert isinstance(result, TuneResult)
    assert result.success is False
    assert "bad.msq" in result.report_text
    assert result.report_path == ""


def test_run_tune_rejects_missing_required_paths():
    cfg = Config(command="tune", log_path="", in_msq="", out_msq="")

    result = run_tune(cfg)

    assert result.success is False
    assert "required" in result.report_text


def test_run_tune_rejects_same_in_and_out_msq(tmp_path):
    same = copy_fixture_msq(tmp_path)
    cfg = Config(
        command="tune",
        log_path=str(write_well_covered_log(tmp_path)),
        in_msq=str(same),
        out_msq=str(same),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert "same file" in result.report_text


def test_run_tune_returns_error_result_for_empty_log_csv(tmp_path):
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("")
    cfg = Config(
        command="tune",
        log_path=str(empty_csv),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert "empty.csv" in result.report_text
    assert result.report_path == ""
    assert not Path(cfg.out_msq).exists()


def test_run_tune_returns_error_result_for_header_only_log_csv(tmp_path):
    # This is exactly what a failed/empty live-logging session (wrong
    # ini, wrong baud, port disconnected immediately) leaves on disk: a
    # header row and zero samples. Very likely in practice -- must not
    # crash with a raw pandas/numpy exception.
    header_only = tmp_path / "header_only.csv"
    header_only.write_text("timestamp,RPMValue,MAPValue,TPSValue,lambdaValue\n")
    cfg = Config(
        command="tune",
        log_path=str(header_only),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert result.report_path == ""
    assert not Path(cfg.out_msq).exists()


def test_run_tune_returns_error_result_for_log_csv_missing_required_columns(tmp_path):
    wrong_columns = tmp_path / "wrong_columns.csv"
    wrong_columns.write_text("foo,bar\n1,2\n")
    cfg = Config(
        command="tune",
        log_path=str(wrong_columns),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert result.report_path == ""
    assert not Path(cfg.out_msq).exists()


def test_run_tune_returns_error_result_for_msq_missing_lambda_table(tmp_path):
    msq_no_lambda = tmp_path / "no_lambda.msq"
    msq_no_lambda.write_text(
        "<?xml version='1.0'?><msq><constants></constants></msq>"
    )
    cfg = Config(
        command="tune",
        log_path=str(write_well_covered_log(tmp_path)),
        in_msq=str(msq_no_lambda),
        out_msq=str(tmp_path / "out.msq"),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert result.report_path == ""
    assert not Path(cfg.out_msq).exists()


def test_run_tune_returns_error_result_for_unwritable_output_dir(tmp_path):
    cfg = Config(
        command="tune",
        log_path=str(write_well_covered_log(tmp_path)),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(tmp_path / "no_such_dir" / "out.msq"),
    )

    result = run_tune(cfg)

    assert result.success is False
    assert "no_such_dir" in result.report_text or "out.msq" in result.report_text


def test_run_tune_succeeds_on_well_covered_log(tmp_path):
    out_msq = tmp_path / "out.msq"
    cfg = Config(
        command="tune",
        log_path=str(write_well_covered_log(tmp_path)),
        in_msq=str(copy_fixture_msq(tmp_path)),
        out_msq=str(out_msq),
    )

    result = run_tune(cfg)

    assert result.success is True
    assert result.report_path == str(out_msq) + ".report.txt"
    assert Path(result.report_path).exists()
    assert out_msq.exists()
    assert "Coverage" in result.report_text
