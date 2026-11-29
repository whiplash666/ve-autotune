from pathlib import Path

import numpy
import pytest

from ve_autotune.msq import MsqTune

FIXTURE_PATH = str(Path(__file__).parent.joinpath("fixtures/sample_tune.msq"))


def test_get_table_reads_ve_table():
    tune = MsqTune(FIXTURE_PATH)
    values, rpm_bins, load_bins = tune.get_table("veTable")
    assert values.shape == (16, 16)
    assert rpm_bins.shape == (16,)
    assert values[0][0] == pytest.approx(29.0)
    assert rpm_bins[0] == pytest.approx(1000.0)
    assert load_bins[0] == pytest.approx(0.0)


def test_set_table_rejects_wrong_shape():
    tune = MsqTune(FIXTURE_PATH)
    with pytest.raises(ValueError):
        tune.set_table("veTable", numpy.zeros((8, 8)))


def test_save_round_trips_modified_values(tmp_path):
    tune = MsqTune(FIXTURE_PATH)
    values, rpm_bins, load_bins = tune.get_table("veTable")
    values[0][0] = 55.5
    tune.set_table("veTable", values)
    out_path = tmp_path / "out.msq"
    tune.save(str(out_path))

    reloaded = MsqTune(str(out_path))
    new_values, _, _ = reloaded.get_table("veTable")
    assert new_values[0][0] == pytest.approx(55.5)


def test_get_lambda_mode_false_when_tune_uses_afr():
    # The real tune this fixture is derived from has
    # <constant name="useLambdaOnInterface">"AFR"</constant> -- lambdaTable
    # is stored in AFR units (e.g. 13.0), not lambda (e.g. 0.885). Getting
    # this wrong silently mixes units and corrupts the VE correction.
    tune = MsqTune(FIXTURE_PATH)
    assert tune.get_lambda_mode() is False


def test_get_stoich_ratio_reads_configured_value():
    tune = MsqTune(FIXTURE_PATH)
    assert tune.get_stoich_ratio() == pytest.approx(14.7)


def test_get_closed_loop_enabled_reads_disabled_flag():
    # Spec requires the tool to warn in the report when closed-loop fuel
    # correction looks enabled, since the dyno-tuning session assumes it's
    # off. The real tune this fixture is derived from has it disabled.
    tune = MsqTune(FIXTURE_PATH)
    assert tune.get_closed_loop_enabled() is False


def test_get_closed_loop_enabled_returns_none_when_absent():
    tune = MsqTune(FIXTURE_PATH)
    element = next(
        e for e in tune._root.iter("{*}constant")
        if e.get("name") == "fuelClosedLoopCorrectionEnabled"
    )
    element.getparent().remove(element)
    assert tune.get_closed_loop_enabled() is None


def test_get_table_rejects_wrong_bin_length(tmp_path):
    # A table whose rows/cols validate as 16x16 but whose *bins* constants
    # are some other length indicates a mismatched/corrupted tune file
    # (Review Focus: ".msq table dimensions not matching the expected
    # 16x16 ... must validate and fail loudly before writing, not
    # silently misalign data"). This must be checked explicitly, not just
    # the table's own rows/cols attributes, since bins are separate
    # constants that could disagree with them.
    bad_path = tmp_path / "bad_bins.msq"
    content = Path(FIXTURE_PATH).read_text()
    # Truncate veLoadBins to 12 values (still syntactically valid XML, still
    # a 16x16 veTable) to simulate a tune whose bins constant disagrees
    # with the table's own declared shape.
    content = content.replace(
        "66.0\n         76.0\n         86.0\n         100.0\n      </constant>\n"
        '        <constant cols="1" digits="0" name="veRpmBins"',
        "66.0\n      </constant>\n"
        '        <constant cols="1" digits="0" name="veRpmBins"',
        1,
    )
    bad_path.write_text(content)
    tune = MsqTune(str(bad_path))
    with pytest.raises(ValueError):
        tune.get_table("veTable")
