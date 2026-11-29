import pandas as pd
import pytest

from ve_autotune.filters import plausible_lambda_mask, shift_lambda, steady_state_mask


def test_steady_state_mask_flags_rapid_rpm_change():
    df = pd.DataFrame(
        {
            "timestamp": [0.0, 0.05, 0.10],
            "RPMValue": [3000, 3010, 4000],
            "TPSValue": [50, 50, 50],
        }
    )
    mask = steady_state_mask(df, max_drpm_dt=2000.0, max_dtps_dt=50.0)
    assert list(mask) == [True, True, False]  # 990 RPM jump in 0.05s = 19800 RPM/s > threshold


def test_shift_lambda_moves_values_earlier():
    df = pd.DataFrame({"timestamp": [0.0, 0.1, 0.2], "lambdaValue": [1.0, 0.9, 0.95]})
    shifted = shift_lambda(df, lag_ms=100)
    assert shifted["lambdaValue"].iloc[0] == pytest.approx(0.9)


def test_plausible_lambda_mask_rejects_out_of_range():
    df = pd.DataFrame({"lambdaValue": [0.5, 0.9, 1.5]})
    mask = plausible_lambda_mask(df, lambda_min=0.65, lambda_max=1.3)
    assert list(mask) == [False, True, False]
