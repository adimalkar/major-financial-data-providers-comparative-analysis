from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from src._markdown import dataframe_to_markdown
from src.data_quality.metrics import (
    clamp_0_100,
    completeness_score,
    consistency_score,
    timeliness_score,
    uniqueness_score,
)
from src.data_quality.rules import evaluate_thresholds, load_quality_config
from src.data_quality.scorecard import (
    _compute_consistency,
    _compute_integrity,
    _compute_timeliness,
    _pairwise_abs_pct_diff,
    build_data_quality_scorecard,
)


def test_completeness_score_simple_case():
    df = pd.DataFrame({"a": [1, None], "b": [1, 2]})
    score = completeness_score(df, ["a", "b"])
    assert 74.0 <= score <= 76.0


def test_completeness_score_penalizes_missing_required_columns():
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
    score = completeness_score(df, ["a", "b", "missing_col"])
    assert score == pytest.approx(200.0 / 3.0)
    assert completeness_score(pd.DataFrame(), ["a"]) == 0.0


def test_uniqueness_score_detects_duplicates():
    df = pd.DataFrame({"id": [1, 1, 2], "v": [10, 11, 12]})
    score = uniqueness_score(df, ["id"])
    assert 66.0 <= score <= 67.0
    assert uniqueness_score(df, ["id", "missing_key"]) == 0.0


def test_timeliness_score_degrades_with_lag():
    fresh = pd.Timestamp("2025-01-10")
    stale = pd.Timestamp("2024-01-10")
    assert timeliness_score(fresh, fresh) == 100.0
    assert timeliness_score(stale, fresh) < 1.0


def test_timeliness_score_handles_nat_and_timezones():
    assert timeliness_score(pd.NaT, pd.Timestamp("2025-01-10")) == 0.0
    assert timeliness_score(pd.Timestamp("2025-01-10"), None) == 0.0
    tz_same_day = pd.Timestamp("2025-01-10 00:00:00-05:00")
    naive_same_day = pd.Timestamp("2025-01-10")
    assert timeliness_score(tz_same_day, naive_same_day) == 100.0
    tz_prev_day = pd.Timestamp("2024-12-30 00:00:00-05:00")
    naive_next_day = pd.Timestamp("2024-12-31")
    assert timeliness_score(tz_prev_day, naive_next_day) == pytest.approx(100.0 * (1.0 - 1.0 / 365.0))


def test_clamp_and_consistency_and_thresholds_edge_cases():
    assert clamp_0_100(float("nan")) == 0.0
    assert clamp_0_100(float("inf")) == 0.0
    assert clamp_0_100(float("-inf")) == 0.0
    assert clamp_0_100(-10.0) == 0.0
    assert clamp_0_100(150.0) == 100.0

    s = pd.Series([-2.0, "2.0", float("inf"), None])
    assert consistency_score(s) == pytest.approx(80.0)
    assert consistency_score(pd.Series([float("inf"), None])) == 0.0

    eval_out = evaluate_thresholds(
        {"a": None, "b": float("nan"), "c": 80.0},
        {"a": 50, "b": 50, "c": 80},
    )
    assert eval_out == {"a_status": "fail", "b_status": "fail", "c_status": "pass"}


def test_scorecard_recognizes_datadate_and_validates_weights(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    pd.DataFrame(
        {
            "Date": ["2024-12-30 00:00:00-05:00"],
            "total_value": [100.0],
            "returns": [0.01],
            "cumulative_returns": [1.01],
        }
    ).to_csv(data_dir / "yahoo_portfolio_history.csv", index=False)
    pd.DataFrame(
        {
            "date": ["2024-12-31"],
            "permno": [1],
            "ticker": ["AAPL"],
            "prc": [100.0],
            "ret": [0.01],
            "cfacpr": [1.0],
        }
    ).to_csv(data_dir / "crsp_daily_data.csv", index=False)
    pd.DataFrame(
        {
            "datadate": ["2025-12-09", "2025-12-15"],
            "gvkey": [1000, 1000],
            "tic": ["AAPL", "AAPL"],
            "prccd": [200.0, np.nan],
            "ajexdi": [1.0, np.nan],
            "trfd": [1.0, np.nan],
        }
    ).to_csv(data_dir / "compustat_daily_prices.csv", index=False)
    pd.DataFrame(columns=["Dividends", "Stock Splits"]).to_csv(
        data_dir / "meta_ticker_yahoo.csv", index=False
    )

    cfg_path = tmp_path / "quality.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "weights": {
                    "coverage_availability": 2.0,
                    "timeliness_reliability": 2.0,
                    "corporate_actions_integrity": 2.0,
                    "historical_survivorship": 2.0,
                    "schema_consistency": 1.0,
                    "cross_source_consistency": 1.0,
                },
                "thresholds": {"timeliness_reliability": 70},
            }
        ),
        encoding="utf-8",
    )

    sc = build_data_quality_scorecard(
        data_dir=data_dir,
        config_path=cfg_path,
        output_csv_path=tmp_path / "out" / "dq.csv",
        output_md_path=tmp_path / "md" / "dq.md",
    )
    comp_row = sc[sc["provider"] == "Compustat"].iloc[0]
    crsp_row = sc[sc["provider"] == "CRSP"].iloc[0]
    yahoo_row = sc[sc["provider"] == "Yahoo"].iloc[0]
    assert comp_row["timeliness_reliability"] == 100.0
    assert comp_row["timeliness_reliability_status"] == "pass"
    # Compustat's 2025-12-15 row only has identifier columns; lag must anchor at 2025-12-09.
    assert crsp_row["timeliness_reliability"] == pytest.approx(100.0 * (1.0 - 343.0 / 365.0))
    assert yahoo_row["timeliness_reliability"] == pytest.approx(100.0 * (1.0 - 344.0 / 365.0))
    assert yahoo_row["corporate_actions_integrity"] == 0.0
    assert 0.0 <= comp_row["weighted_score"] <= 100.0

    bad_cfg = tmp_path / "bad_quality.yaml"
    bad_cfg.write_text(
        yaml.safe_dump({"weights": {"coverage_availability": -1.0}, "thresholds": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        build_data_quality_scorecard(
            data_dir=data_dir,
            config_path=bad_cfg,
            output_csv_path=tmp_path / "out2" / "dq.csv",
            output_md_path=tmp_path / "md2" / "dq.md",
        )


def test_build_data_quality_scorecard(tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    scorecard = build_data_quality_scorecard(
        data_dir=root / "FE511_Project",
        config_path=root / "config" / "quality_thresholds.yaml",
        output_csv_path=tmp_path / "dq.csv",
        output_md_path=tmp_path / "dq.md",
    )
    assert not scorecard.empty
    assert {"provider", "weighted_score"}.issubset(scorecard.columns)
    comp = scorecard[scorecard["provider"] == "Compustat"].iloc[0]
    crsp = scorecard[scorecard["provider"] == "CRSP"].iloc[0]
    yahoo = scorecard[scorecard["provider"] == "Yahoo"].iloc[0]
    assert comp["timeliness_reliability"] == 100.0
    assert crsp["timeliness_reliability"] == pytest.approx(100.0 * (1.0 - 343.0 / 365.0))
    assert yahoo["timeliness_reliability"] == pytest.approx(100.0 * (1.0 - 344.0 / 365.0))
    assert yahoo["cross_source_consistency"] > 95.0
    assert crsp["cross_source_consistency"] > 97.0
    assert comp["cross_source_consistency"] > 97.0
    md_text = (tmp_path / "dq.md").read_text(encoding="utf-8")
    assert "| provider" in md_text
    assert "Compustat" in md_text


def test_config_and_weight_validation_and_markdown_helper(tmp_path: Path):
    null_weights_cfg = tmp_path / "null_weights.yaml"
    null_weights_cfg.write_text("weights: null\nthresholds: {}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_quality_config(null_weights_cfg)

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    pd.DataFrame(
        {"Date": ["2024-01-02"], "total_value": [100.0], "returns": [0.0], "cumulative_returns": [1.0]}
    ).to_csv(data_dir / "yahoo_portfolio_history.csv", index=False)
    pd.DataFrame(
        {"date": ["2024-01-02"], "permno": [1], "ticker": ["AAPL"], "prc": [100.0], "ret": [0.0]}
    ).to_csv(data_dir / "crsp_daily_data.csv", index=False)
    pd.DataFrame(
        {"datadate": ["2024-01-02"], "gvkey": [1], "tic": ["AAPL"], "prccd": [100.0]}
    ).to_csv(data_dir / "compustat_daily_prices.csv", index=False)

    bool_weight_cfg = tmp_path / "bool_weight.yaml"
    bool_weight_cfg.write_text(
        yaml.safe_dump({"weights": {"coverage_availability": True}, "thresholds": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        build_data_quality_scorecard(
            data_dir=data_dir,
            config_path=bool_weight_cfg,
            output_csv_path=tmp_path / "dq.csv",
            output_md_path=tmp_path / "dq.md",
        )

    assert dataframe_to_markdown(pd.DataFrame()) == ""
    sample = pd.DataFrame({"name": ["a|b", None], "score": [12.5, np.nan]})
    md = dataframe_to_markdown(sample)
    assert "a\\|b" in md
    assert "12.5" in md

    dup_cols = pd.DataFrame([[1, "x"]], columns=["col", "col"])
    dup_md = dataframe_to_markdown(dup_cols)
    assert "|----:|:----|" in dup_md
    assert "|   1 | x   |" in dup_md


def test_compute_consistency_uses_relative_percent_diff(tmp_path: Path):
    # Identical $1.00 gap on $1000 prices is 0.1% (high score), not 1.0%.
    high_dir = tmp_path / "high"
    high_dir.mkdir()
    pd.DataFrame(
        {
            "Yahoo_Close": [999.5, 0.0, np.inf],
            "CRSP_Close": [1000.5, 0.0, 100.0],
            "Compustat_Close": [1000.5, 0.0, 100.0],
            "Yahoo_vs_CRSP_Diff": [1.0, 0.0, 0.0],
            "Yahoo_vs_Comp_Diff": [1.0, 0.0, 0.0],
            "CRSP_vs_Comp_Diff": [0.0, 0.0, 0.0],
        }
    ).to_csv(high_dir / "price_comparison_analysis.csv", index=False)
    high_scores = _compute_consistency(high_dir)
    assert high_scores["Yahoo"] == pytest.approx(99.0)
    # Valid pairs for CRSP/Compustat are [0.1, 0.0, 0.0] (median 0.0 -> 100.0).
    assert high_scores["CRSP"] == pytest.approx(100.0)
    assert high_scores["Compustat"] == pytest.approx(100.0)

    # Identical $1.00 gap on ~$10 prices is ~9.52% (low score), not 1.0%.
    low_dir = tmp_path / "low"
    low_dir.mkdir()
    pd.DataFrame(
        {
            "Yahoo_Close": [10.0],
            "CRSP_Close": [11.0],
            "Compustat_Close": [11.0],
            "Yahoo_vs_CRSP_Diff": [1.0],
            "Yahoo_vs_Comp_Diff": [1.0],
            "CRSP_vs_Comp_Diff": [0.0],
        }
    ).to_csv(low_dir / "price_comparison_analysis.csv", index=False)
    low_scores = _compute_consistency(low_dir)
    expected_pct = (1.0 / 10.5) * 100.0
    assert low_scores["Yahoo"] == pytest.approx(100.0 * (1.0 - expected_pct / 10.0))
    assert low_scores["CRSP"] == pytest.approx(100.0 * (1.0 - (expected_pct / 2.0) / 10.0))
    assert low_scores["Compustat"] == pytest.approx(100.0 * (1.0 - (expected_pct / 2.0) / 10.0))

    # Fallback to precomputed *_Diff columns when close-price columns are absent.
    fallback_dir = tmp_path / "fallback"
    fallback_dir.mkdir()
    pd.DataFrame(
        {
            "Yahoo_vs_CRSP_Diff": [2.0],
            "Yahoo_vs_Comp_Diff": [2.0],
            "CRSP_vs_Comp_Diff": [0.0],
        }
    ).to_csv(fallback_dir / "price_comparison_analysis.csv", index=False)
    fb_scores = _compute_consistency(fallback_dir)
    assert fb_scores["Yahoo"] == pytest.approx(80.0)
    assert fb_scores["CRSP"] == pytest.approx(90.0)
    assert fb_scores["Compustat"] == pytest.approx(90.0)


def test_compute_timeliness_excludes_identifier_only_placeholders():
    frames = {
        "Yahoo": pd.DataFrame({"Date": ["2025-12-08"], "total_value": [100.0]}),
        "CRSP": pd.DataFrame(
            {
                "date": ["2025-12-09", "2025-12-20"],
                "permno": [1, 2],
                "ticker": ["A", "B"],
                "prc": [50.0, np.nan],
            }
        ),
        "Compustat": pd.DataFrame(
            {
                "datadate": ["2025-12-09", "2025-12-15"],
                "gvkey": [100, 200],
                "tic": ["A", "B"],
                "prccd": [50.0, np.nan],
            }
        ),
    }
    scores = _compute_timeliness(frames)
    assert scores["CRSP"] == 100.0
    assert scores["Compustat"] == 100.0
    assert scores["Yahoo"] == pytest.approx(100.0 * (1.0 - 1.0 / 365.0))

    # Frames with only date + identifier columns still fall back cleanly instead of returning 0.0.
    id_only = {
        "CRSP": pd.DataFrame({"date": ["2025-12-09"], "permno": [1], "ticker": ["A"]}),
        "Compustat": pd.DataFrame({"datadate": ["2025-12-09"], "gvkey": [100], "tic": ["A"]}),
    }
    assert _compute_timeliness(id_only) == {"CRSP": 100.0, "Compustat": 100.0}


def test_scorecard_handles_duplicate_date_and_factor_columns(tmp_path: Path):
    frames = {
        "Yahoo": pd.DataFrame(
            [["2025-12-08", "2025-12-08", 100.0]],
            columns=["Date", "Date", "total_value"],
        ),
        "CRSP": pd.DataFrame(
            [["2025-12-09", "2025-12-09", 50.0, 1.0, 1.0]],
            columns=["date", "date", "prc", "cfacpr", "cfacpr"],
        ),
        "Compustat": pd.DataFrame(
            [["2025-12-09", "2025-12-09", 50.0, 1.0, 1.0, np.nan, np.nan]],
            columns=[
                "datadate",
                "datadate",
                "prccd",
                "ajexdi",
                "ajexdi",
                "trfd",
                "trfd",
            ],
        ),
    }
    timeliness = _compute_timeliness(frames)
    assert timeliness["CRSP"] == 100.0
    assert timeliness["Compustat"] == 100.0
    assert timeliness["Yahoo"] == pytest.approx(100.0 * (1.0 - 1.0 / 365.0))

    integrity = _compute_integrity(tmp_path, frames)
    assert integrity["Yahoo"] == 0.0
    assert integrity["CRSP"] == 100.0
    assert integrity["Compustat"] == 50.0


def test_load_quality_config_and_evaluate_thresholds_validation(tmp_path: Path):
    for bad_yaml in [
        "weights: {a: 1}\nthresholds: {a: not_a_number}\n",
        "weights: {a: 1}\nthresholds: {a: true}\n",
        "weights: {a: 1}\nthresholds: {a: .inf}\n",
        "weights: {a: 1}\nthresholds: {a: .nan}\n",
    ]:
        cfg = tmp_path / "bad_thresh.yaml"
        cfg.write_text(bad_yaml, encoding="utf-8")
        with pytest.raises(ValueError):
            load_quality_config(cfg)

    for bad_thresh in [True, "bad", float("inf"), float("nan")]:
        with pytest.raises(ValueError):
            evaluate_thresholds({"a": 50.0}, {"a": bad_thresh})  # type: ignore[dict-item]

    out = evaluate_thresholds(
        {
            "inf_score": float("inf"),
            "neg_inf_score": float("-inf"),
            "bool_score": True,  # type: ignore[dict-item]
            "valid_pass": 80.0,
        },
        {
            "inf_score": 50.0,
            "neg_inf_score": 0.0,
            "bool_score": 1.0,
            "valid_pass": 80.0,
        },
    )
    assert out == {
        "inf_score_status": "fail",
        "neg_inf_score_status": "pass",
        "bool_score_status": "fail",
        "valid_pass_status": "pass",
    }


def test_pairwise_diff_fallback_and_duplicate_cols_and_integrity_nonfinite(
    tmp_path: Path,
):
    dup_comp = pd.DataFrame(
        [[99.0, 99.0, 101.0, 101.0, 0.0]],
        columns=[
            "Yahoo_Close",
            "Yahoo_Close",
            "CRSP_Close",
            "CRSP_Close",
            "Yahoo_vs_CRSP_Diff",
        ],
    )
    diff = _pairwise_abs_pct_diff(
        dup_comp, "Yahoo_Close", "CRSP_Close", "Yahoo_vs_CRSP_Diff"
    )
    assert diff.iloc[0] == pytest.approx(2.0)

    # All-NaN close columns should fall back to precomputed *_Diff columns.
    fb_dir = tmp_path / "all_nan_close"
    fb_dir.mkdir()
    pd.DataFrame(
        {
            "Yahoo_Close": [np.nan, 0.0],
            "CRSP_Close": [np.nan, 0.0],
            "Compustat_Close": [np.nan, 0.0],
            "Yahoo_vs_CRSP_Diff": [2.0, np.inf],
            "Yahoo_vs_Comp_Diff": [2.0, 2.0],
            "CRSP_vs_Comp_Diff": [0.0, 0.0],
        }
    ).to_csv(fb_dir / "price_comparison_analysis.csv", index=False)
    fb_scores = _compute_consistency(fb_dir)
    # Valid diffs: Yahoo=[2, 2, 2] (median 2 -> 80), CRSP=[2, 0, 0] (median 0 -> 100),
    # Compustat=[2, 2, 0, 0] (median 1 -> 90).
    assert fb_scores["Yahoo"] == pytest.approx(80.0)
    assert fb_scores["CRSP"] == pytest.approx(100.0)
    assert fb_scores["Compustat"] == pytest.approx(90.0)

    # Non-finite values in Yahoo Dividends/Stock Splits must not count as events.
    meta_dir = tmp_path / "yahoo_nonfinite"
    meta_dir.mkdir()
    pd.DataFrame(
        {
            "Dividends": [np.inf, -np.inf, 0.0, 0.25],
            "Stock Splits": [0.0, np.nan, np.inf, 0.0],
        }
    ).to_csv(meta_dir / "meta_ticker_yahoo.csv", index=False)
    empty_frames = {
        "Yahoo": pd.DataFrame(),
        "CRSP": pd.DataFrame(),
        "Compustat": pd.DataFrame(),
    }
    integrity = _compute_integrity(meta_dir, empty_frames)
    assert integrity["Yahoo"] == pytest.approx(25.0)
