import numpy
import pandas as pd
import pytest

from ve_autotune.autotune import compute_correction


def test_compute_correction_updates_well_covered_cell():
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[80.0, 85.0], [82.0, 88.0]])
    log_df = pd.DataFrame(
        {
            "RPMValue": [3000] * 5,
            "MAPValue": [50] * 5,
            "lambdaValue": [0.9] * 5,  # richer than target 1.0 -> VE should decrease
        }
    )
    target = lambda rpm, load: 1.0
    new_values, reports = compute_correction(
        log_df, rpm_bins, load_bins, old_values, target, coverage_min=3, smoothing_pct=15.0
    )
    assert new_values[0][0] < old_values[0][0]
    assert reports[0].updated is True


def test_compute_correction_leaves_uncovered_cell_unchanged():
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[80.0, 85.0], [82.0, 88.0]])
    log_df = pd.DataFrame({"RPMValue": [], "MAPValue": [], "lambdaValue": []})
    new_values, reports = compute_correction(
        log_df, rpm_bins, load_bins, old_values, lambda r, l: 1.0, coverage_min=3, smoothing_pct=15.0
    )
    assert (new_values == old_values).all()
    assert all(not r.updated for r in reports)


def test_compute_correction_gates_on_weighted_coverage_not_raw_count():
    # Samples sitting almost exactly on the rpm=3000 bin contribute full
    # weight to (rpm_idx=0, *) and only a tiny bilinear sliver of weight to
    # the neighboring (rpm_idx=1, *) cell -- but each sample still counts
    # as one raw row there. Global Constraints require gating on
    # >= coverage_min *weighted* samples, not raw row count: 5 samples each
    # contributing ~0.01 weight must NOT be treated as 5 covered samples.
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[80.0, 85.0], [82.0, 88.0]])
    log_df = pd.DataFrame(
        {
            "RPMValue": [3010] * 5,  # 99% weight on rpm_idx=0, 1% on rpm_idx=1
            "MAPValue": [50] * 5,  # exactly load_bins[0] -> 100% weight on load_idx=0
            "lambdaValue": [0.9] * 5,
        }
    )
    new_values, reports = compute_correction(
        log_df, rpm_bins, load_bins, old_values, lambda r, l: 1.0, coverage_min=3, smoothing_pct=15.0
    )
    # (rpm_idx=1, load_idx=0) received 5 raw rows but only ~0.05 total
    # weight -- nowhere near coverage_min=3 weighted samples.
    cell_1_0 = next(r for r in reports if r.rpm_bin == 1 and r.load_bin == 0)
    assert cell_1_0.updated is False
    assert new_values[1][0] == old_values[1][0]


def test_compute_correction_direct_mode_overwrites_with_measured_value():
    # lambdaTable's own correction (per the approved "write achieved values
    # as new targets" decision) must replace the cell with the measured
    # value converted to the table's storage units -- NOT
    # old_value * (measured/target), which only happens to look right when
    # old_value == target's storage value.
    rpm_bins = numpy.array([3000, 4000])
    load_bins = numpy.array([50, 100])
    old_values = numpy.array([[13.0, 85.0], [82.0, 88.0]])  # AFR units, old=13.0
    log_df = pd.DataFrame(
        {
            "RPMValue": [3000] * 5,
            "MAPValue": [50] * 5,
            "lambdaValue": [0.88] * 5,
        }
    )
    stoich = 14.7
    new_values, reports = compute_correction(
        log_df,
        rpm_bins,
        load_bins,
        old_values,
        lambda r, l: 1.0,  # unused in direct mode
        coverage_min=2,  # 5 samples >= 2*coverage_min, so smoothing doesn't blend the result
        smoothing_pct=15.0,
        mode="direct",
        value_transform=lambda measured_lambda: measured_lambda * stoich,
    )
    assert new_values[0][0] == pytest.approx(0.88 * 14.7)
    assert reports[0].updated is True
