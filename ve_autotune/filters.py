import numpy
import pandas


def steady_state_mask(
    df: pandas.DataFrame, max_drpm_dt: float, max_dtps_dt: float
) -> pandas.Series:
    dt = df["timestamp"].diff()
    drpm_dt = df["RPMValue"].diff() / dt
    dtps_dt = df["TPSValue"].diff() / dt
    mask = (drpm_dt.abs() <= max_drpm_dt) & (dtps_dt.abs() <= max_dtps_dt)
    # First row has no previous sample to diff against; treat it as steady.
    mask.iloc[0] = True
    return mask


def shift_lambda(df: pandas.DataFrame, lag_ms: float) -> pandas.DataFrame:
    shifted = df.copy()
    sample_times = df["timestamp"] + (lag_ms / 1000.0)
    shifted["lambdaValue"] = numpy.interp(sample_times, df["timestamp"], df["lambdaValue"])
    return shifted


def plausible_lambda_mask(
    df: pandas.DataFrame, lambda_min: float, lambda_max: float
) -> pandas.Series:
    return (df["lambdaValue"] >= lambda_min) & (df["lambdaValue"] <= lambda_max)
