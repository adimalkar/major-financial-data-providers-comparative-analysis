from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src._dates import normalize_date_series
from src.finance.factor_model import _ols_alpha_beta
from src.finance.returns import (
    _build_compustat_returns,
    _clean_return_series,
    _to_datetime,
    build_market_proxy,
)
from src.finance.risk_metrics import (
    annualized_return,
    annualized_volatility,
    max_drawdown,
    sharpe_ratio,
    sortino_ratio,
)
from src.finance.scenario_analysis import _window_sensitivity, build_scenario_sensitivity


def test_annualized_return_positive_series():
    returns = pd.Series([0.01] * 252)
    value = annualized_return(returns)
    assert value > 0


def test_annualized_return_edge_cases():
    assert annualized_return(pd.Series(dtype=float)) == 0.0
    assert annualized_return(pd.Series([-1.0])) == -1.0
    assert annualized_return(pd.Series([-1.5, 0.2])) == -1.0
    # NaN / inf entries must not inflate the observation-count denominator.
    r_clean = annualized_return(pd.Series([0.01, 0.02]))
    r_dirty = annualized_return(pd.Series([0.01, np.nan, np.inf, 0.02]))
    assert r_dirty == pytest.approx(r_clean)


def test_annualized_volatility_edge_cases():
    assert annualized_volatility(pd.Series(dtype=float)) == 0.0
    assert annualized_volatility(pd.Series([0.03])) == 0.0
    assert annualized_volatility(pd.Series([0.03, np.nan])) == 0.0


def test_sharpe_ratio_flat_series():
    returns = pd.Series([0.0] * 50)
    assert sharpe_ratio(returns) == 0.0
    assert sharpe_ratio(pd.Series([0.01] * 20)) == 0.0
    assert sharpe_ratio(pd.Series([0.02])) == 0.0


def test_sortino_ratio_uses_mar_downside_deviation():
    assert sortino_ratio(pd.Series(dtype=float)) == 0.0
    assert sortino_ratio(pd.Series([0.02, 0.03, 0.01]), risk_free_annual=0.0) == 0.0

    # Identical negative returns should yield finite downside deviation, not 0.0 from std(ddof=1).
    returns = pd.Series([0.02, 0.02, -0.05, -0.05])
    expected_downside_dev = np.sqrt(np.mean(np.array([0.0, 0.0, -0.05, -0.05]) ** 2))
    expected_sortino = (returns.mean() / expected_downside_dev) * np.sqrt(252)
    assert sortino_ratio(returns, risk_free_annual=0.0) == pytest.approx(expected_sortino)

    # Single downside day out of 10 must not return 0.0 due to ddof=1 NaN.
    single_crash = pd.Series([0.01] * 9 + [-0.10])
    assert sortino_ratio(single_crash, risk_free_annual=0.0) < 0.0


def test_max_drawdown_expected_sign():
    returns = pd.Series([0.10, -0.20, 0.05])
    dd = max_drawdown(returns)
    assert dd == pytest.approx(-0.20)


def test_max_drawdown_initial_loss_and_wipeout():
    assert max_drawdown(pd.Series(dtype=float)) == 0.0
    assert max_drawdown(pd.Series([-0.20])) == pytest.approx(-0.20)
    assert max_drawdown(pd.Series([-0.10, -0.10])) == pytest.approx(-0.19)
    assert max_drawdown(pd.Series([0.10, -1.0, 0.50])) == pytest.approx(-1.0)
    assert max_drawdown(pd.Series([-1.5, 0.5])) == pytest.approx(-1.0)


def test_max_drawdown_avoids_wealth_overflow():
    # Previously cumprod() overflowed float64 (~1.8e308), making inf/inf NaN -> 0.0.
    assert max_drawdown(pd.Series([1.0] * 1100 + [-0.5])) == pytest.approx(-0.5)
    assert max_drawdown(pd.Series([2.0] * 700 + [-0.2])) == pytest.approx(-0.2)
    assert max_drawdown(pd.Series([1.0] * 1100 + [-1.0])) == pytest.approx(-1.0)
    assert max_drawdown(pd.Series([1.0] * 1100)) == pytest.approx(0.0)


def test_timezone_date_normalization_aligns_providers():
    dates = pd.Series(
        [
            "2024-01-02 00:00:00-05:00",
            "2024-06-03 00:00:00-04:00",
            "2024-07-01 00:00:00+05:30",
        ]
    )
    parsed = _to_datetime(dates)
    assert list(parsed) == [
        pd.Timestamp("2024-01-02"),
        pd.Timestamp("2024-06-03"),
        pd.Timestamp("2024-07-01"),
    ]

    idx_tz = _to_datetime(pd.Series(["2024-01-02 00:00:00-05:00", "2024-01-03 00:00:00-05:00"]))
    idx_naive = _to_datetime(pd.Series(["2024-01-02", "2024-01-03"]))
    y = pd.Series([0.02, 0.04], index=idx_tz, name="Yahoo")
    c = pd.Series([0.00, 0.02], index=idx_naive, name="CRSP")
    proxy = build_market_proxy({"Yahoo": y, "CRSP": c})
    assert list(proxy.values) == pytest.approx([0.01, 0.03])
    assert build_market_proxy({}).empty

    # Mixed date-string formats in a single Series must not coerce to NaT.
    mixed = normalize_date_series(
        pd.Series(["2024-01-02 00:00:00-05:00", "2024-01-03"])
    )
    assert list(mixed) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
    mixed_rev = normalize_date_series(
        pd.Series(["2024-01-02", "2024-01-03 00:00:00-05:00"])
    )
    assert list(mixed_rev) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]

    # Named UTC/GMT suffixes and mixed tz-aware/naive strings must yield tz-naive dates.
    named_tz = normalize_date_series(
        pd.Series(["2024-01-02 00:00:00 UTC", "2024-01-03 00:00:00 GMT"])
    )
    assert getattr(named_tz.dt, "tz", None) is None
    assert list(named_tz) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]

    mixed_utc = normalize_date_series(
        pd.Series(
            [
                "2024-01-02 00:00:00 UTC",
                "2024-01-03",
                "2024-01-04 00:00:00-05:00",
                "2024-01-05 16:30:00 gmt",
            ]
        )
    )
    assert getattr(mixed_utc.dt, "tz", None) is None
    assert list(mixed_utc) == [
        pd.Timestamp("2024-01-02"),
        pd.Timestamp("2024-01-03"),
        pd.Timestamp("2024-01-04"),
        pd.Timestamp("2024-01-05"),
    ]

    # Direct tz-aware DatetimeIndex inputs align with tz-naive DatetimeIndex inputs.
    tz_series = pd.Series(
        [0.01, 0.02, -0.01, 0.03, 0.01],
        index=pd.date_range("2024-01-01", periods=5, freq="D", tz="America/New_York"),
    )
    naive_series = pd.Series(
        [0.01, 0.02, -0.01, 0.03, 0.01],
        index=pd.date_range("2024-01-01", periods=5, freq="D"),
    )
    proxy_mixed_tz = build_market_proxy({"A": tz_series, "B": naive_series})
    assert len(proxy_mixed_tz) == 5
    fit = _ols_alpha_beta(tz_series, naive_series)
    assert fit["beta"] == pytest.approx(1.0)
    assert fit["r_squared"] == pytest.approx(1.0)


def test_compustat_returns_adjusts_splits_and_ignores_bad_prices():
    df = pd.DataFrame(
        {
            "gvkey": ["001", "001", "001"],
            "datadate": ["2020-08-28", "2020-08-31", "2020-09-01"],
            "prccd": [400.0, 100.0, 0.0],
            "ajexdi": [4.0, 1.0, 1.0],
            "trfd": [1.0, 1.0, 1.0],
        }
    )
    ret = _build_compustat_returns(df)
    assert len(ret) == 1
    assert ret.iloc[0] == pytest.approx(0.0)

    df_inf = pd.DataFrame(
        {
            "gvkey": ["001", "001"],
            "datadate": ["2020-08-28", "2020-08-31"],
            "prccd": [100.0, 110.0],
            "ajexdi": [np.inf, 1.0],
            "trfd": [1.0, np.inf],
        }
    )
    ret_inf = _build_compustat_returns(df_inf)
    assert len(ret_inf) == 1
    assert ret_inf.iloc[0] == pytest.approx(0.10)


def test_compustat_returns_fills_missing_factors_per_security():
    # Missing/invalid ajexdi or trfd mid-series must not reset to 1.0 (fake jump/crash).
    df = pd.DataFrame(
        {
            "gvkey": ["001", "001", "001", "002", "002"],
            "datadate": [
                "2024-01-04",
                "2024-01-02",
                "2024-01-03",
                "2024-01-02",
                "2024-01-03",
            ],
            "prccd": [100.0, 100.0, 100.0, 50.0, 55.0],
            "ajexdi": [4.0, 4.0, np.nan, np.nan, np.nan],
            "trfd": [2.0, 2.0, -1.0, np.nan, np.nan],
        }
    )
    ret = _build_compustat_returns(df)
    # 2024-01-03: gvkey 001 is 0.0% (not +100%/-50%), gvkey 002 is +10.0% -> avg +5.0%.
    assert ret.loc[pd.Timestamp("2024-01-03")] == pytest.approx(0.05)
    # 2024-01-04: gvkey 001 is 0.0%.
    assert ret.loc[pd.Timestamp("2024-01-04")] == pytest.approx(0.0)


def test_clean_return_series_handles_object_index_with_mixed_timezones():
    idx = pd.Index(
        [
            pd.Timestamp("2024-01-02 00:00:00-05:00"),
            pd.Timestamp("2024-01-02"),
            pd.Timestamp("2024-01-03 16:00:00+00:00"),
        ],
        dtype=object,
    )
    cleaned = _clean_return_series(pd.Series([0.02, 0.04, 0.01], index=idx))
    assert list(cleaned.index) == [
        pd.Timestamp("2024-01-02"),
        pd.Timestamp("2024-01-03"),
    ]
    assert list(cleaned.values) == pytest.approx([0.03, 0.01])


def test_ols_alpha_beta_degenerate_and_duplicate_inputs():
    idx = pd.date_range("2024-01-01", periods=20, freq="D")
    const_mkt = pd.Series([0.001] * 20, index=idx)
    y = pd.Series(np.linspace(0.0, 0.01, 20), index=idx)
    fit = _ols_alpha_beta(y, const_mkt)
    assert fit["beta"] == 0.0
    assert fit["r_squared"] == 0.0

    # Duplicate timestamps and extreme negative returns should not crash or flip alpha sign.
    dup_idx = pd.DatetimeIndex([pd.Timestamp("2024-01-01")] * 6 + list(idx[1:10]))
    y_crash = pd.Series([-1.2] * len(dup_idx), index=dup_idx)
    x_valid = pd.Series(np.linspace(-0.02, 0.02, len(dup_idx)), index=dup_idx)
    fit_crash = _ols_alpha_beta(y_crash, x_valid)
    assert fit_crash["alpha_annual"] == -1.0
    assert 0.0 <= fit_crash["r_squared"] <= 1.0


def test_scenario_analysis_empty_regime_and_invalid_window(tmp_path: Path):
    with pytest.raises(ValueError):
        _window_sensitivity(pd.Series([0.01, 0.02]), [0])

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    dates = pd.date_range("2024-01-01", periods=10, freq="D").strftime("%Y-%m-%d")
    pd.DataFrame({"Date": dates, "returns": [0.01] * 10}).to_csv(
        data_dir / "yahoo_portfolio_history.csv", index=False
    )
    pd.DataFrame({"date": dates, "returns": [0.02] * 10}).to_csv(
        data_dir / "crsp_portfolio_history.csv", index=False
    )
    pd.DataFrame(
        {
            "gvkey": ["001"] * 10,
            "datadate": dates,
            "prccd": np.linspace(100.0, 110.0, 10),
            "ajexdi": [1.0] * 10,
            "trfd": [1.0] * 10,
        }
    ).to_csv(data_dir / "compustat_daily_prices.csv", index=False)

    out_df = build_scenario_sensitivity(data_dir, tmp_path / "scenario.csv")
    assert not out_df.isna().any().any()
    assert (out_df["bear_mean_return"] == 0.0).all()


def test_ols_alpha_beta_avoids_overflow_on_large_returns():
    import warnings

    idx = pd.date_range("2024-01-01", periods=5, freq="D")
    huge = pd.Series([1e155, -1e155, 1e155, -1e155, 1e155], index=idx)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fit = _ols_alpha_beta(huge, huge)
    assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]
    assert fit["beta"] == pytest.approx(1.0)
    assert fit["r_squared"] == pytest.approx(1.0)
    assert fit["alpha_annual"] == pytest.approx(0.0)

    # Constant y with varying x yields beta=0, r_squared=0.
    const_y = pd.Series([0.001] * 5, index=idx)
    varying_x = pd.Series([-0.02, -0.01, 0.0, 0.01, 0.02], index=idx)
    fit_const = _ols_alpha_beta(const_y, varying_x)
    assert fit_const["beta"] == 0.0
    assert fit_const["r_squared"] == 0.0
    assert np.isfinite(fit_const["alpha_annual"])

    # Tiny variance (var_x <= 1e-18) still takes degenerate branch.
    tiny_x = pd.Series([-1e-10, 0.0, 1e-10, 0.0, 1e-10], index=idx)
    fit_tiny = _ols_alpha_beta(varying_x, tiny_x)
    assert fit_tiny["beta"] == 0.0
    assert fit_tiny["r_squared"] == 0.0

    # Overflowed mean returns safe zeros without crashing.
    overflow_mean = pd.Series([1e308] * 6, index=pd.date_range("2024-01-01", periods=6))
    fit_ov = _ols_alpha_beta(overflow_mean, overflow_mean)
    assert fit_ov == {"alpha_annual": 0.0, "beta": 0.0, "r_squared": 0.0}


def test_compustat_returns_drops_nonfinite_adjusted_price():
    df = pd.DataFrame(
        {
            "gvkey": ["001", "001", "001"],
            "datadate": ["2024-01-02", "2024-01-03", "2024-01-04"],
            "prccd": [1e308, 100.0, 110.0],
            "ajexdi": [1e-10, 1.0, 1.0],
            "trfd": [1.0, 1.0, 1.0],
        }
    )
    ret = _build_compustat_returns(df)
    assert list(ret.index) == [pd.Timestamp("2024-01-04")]
    assert ret.iloc[0] == pytest.approx(0.10)


def test_window_sensitivity_sorts_index_and_rejects_bool_window():
    unsorted = pd.Series(
        [1.0, 0.0, 0.0],
        index=pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"]),
    )
    assert _window_sensitivity(unsorted, [1]) == {"mean_return_1d": pytest.approx(1.0)}
    assert _window_sensitivity(unsorted, [2]) == {"mean_return_2d": pytest.approx(0.5)}

    with pytest.raises(ValueError):
        _window_sensitivity(unsorted, [True])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        _window_sensitivity(unsorted, [False])  # type: ignore[list-item]
