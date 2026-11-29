from dataclasses import dataclass
from typing import Callable

import numpy
import pandas


@dataclass
class CellReport:
    rpm_bin: int
    load_bin: int
    samples: float
    old_value: float
    new_value: float
    updated: bool


def _axis_weights(value: float, bins: numpy.ndarray) -> list[tuple[int, float]]:
    """Bilinear weights of `value` onto the 1 or 2 nearest indices in `bins`."""
    n = len(bins)
    idx = int(numpy.searchsorted(bins, value))
    if idx <= 0:
        return [(0, 1.0)]
    if idx >= n:
        return [(n - 1, 1.0)]
    lo, hi = idx - 1, idx
    span = bins[hi] - bins[lo]
    if span == 0:
        return [(lo, 1.0)]
    frac = (value - bins[lo]) / span
    return [(lo, 1.0 - frac), (hi, frac)]


def compute_correction(
    log_df: pandas.DataFrame,
    rpm_bins: numpy.ndarray,
    load_bins: numpy.ndarray,
    old_values: numpy.ndarray,
    target_lookup: Callable[[float, float], float],
    coverage_min: int,
    smoothing_pct: float,
    *,
    mode: str = "multiplicative",
    value_transform: Callable[[float], float] = lambda x: x,
) -> tuple[numpy.ndarray, list[CellReport]]:
    """Correct a 2D table (indexed [rpm_idx][load_idx]) against logged data.

    Each log row contributes, via inverse-distance (bilinear) weighting, to
    up to 4 neighboring (rpm_bin, load_bin) cells. A cell is updated only
    once it has accumulated at least `coverage_min` *weighted* samples
    (not raw row count -- a row near a bin boundary can contribute a tiny
    sliver of weight to a neighboring cell while still counting as one raw
    row, which must not look like real coverage there); otherwise it is
    left at its old value. An updated cell whose correction deviates from
    its orthogonal neighbors' average by more than `smoothing_pct`, while
    still under 2x coverage_min weighted samples, is blended 50/50 with
    that neighbor average.

    `mode="multiplicative"` (default, used for veTable) sets
    new_value = old_value * (measured / target_lookup(rpm, load)).
    `mode="direct"` (used for lambdaTable, whose own correction writes the
    achieved mixture back as the new target rather than scaling the old
    value) sets new_value = value_transform(measured) and ignores
    `target_lookup` entirely.
    """
    if mode not in ("multiplicative", "direct"):
        raise ValueError(f"unknown mode {mode!r}")
    n_rpm = len(rpm_bins)
    n_load = len(load_bins)
    weight_sum = numpy.zeros((n_rpm, n_load))
    weighted_lambda_sum = numpy.zeros((n_rpm, n_load))

    for _, row in log_df.iterrows():
        rpm_weights = _axis_weights(row["RPMValue"], rpm_bins)
        load_weights = _axis_weights(row["MAPValue"], load_bins)
        for rpm_idx, rw in rpm_weights:
            for load_idx, lw in load_weights:
                w = rw * lw
                if w <= 0:
                    continue
                weight_sum[rpm_idx, load_idx] += w
                weighted_lambda_sum[rpm_idx, load_idx] += w * row["lambdaValue"]

    new_values = old_values.astype(float).copy()
    reports: list[CellReport] = []
    for rpm_idx in range(n_rpm):
        for load_idx in range(n_load):
            weighted_samples = weight_sum[rpm_idx, load_idx]
            old_value = old_values[rpm_idx, load_idx]
            updated = False
            new_value = old_value

            if weighted_samples >= coverage_min:
                measured = weighted_lambda_sum[rpm_idx, load_idx] / weighted_samples
                if mode == "multiplicative":
                    target = target_lookup(rpm_bins[rpm_idx], load_bins[load_idx])
                    new_value = old_value * (measured / target)
                else:  # mode == "direct"
                    new_value = value_transform(measured)

                neighbor_values = []
                for d_rpm, d_load in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    ni, nj = rpm_idx + d_rpm, load_idx + d_load
                    if 0 <= ni < n_rpm and 0 <= nj < n_load:
                        neighbor_values.append(old_values[ni, nj])
                if neighbor_values:
                    neighbor_avg = sum(neighbor_values) / len(neighbor_values)
                    if (
                        neighbor_avg != 0
                        and abs(new_value - neighbor_avg) / neighbor_avg * 100 > smoothing_pct
                        and weighted_samples < 2 * coverage_min
                    ):
                        new_value = 0.5 * new_value + 0.5 * neighbor_avg

                new_values[rpm_idx, load_idx] = new_value
                updated = True

            reports.append(
                CellReport(
                    rpm_idx, load_idx, weighted_samples, old_value, new_value, updated
                )
            )

    return new_values, reports
