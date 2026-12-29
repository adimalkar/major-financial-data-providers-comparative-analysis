from pathlib import Path

import pandas as pd

import run_analysis


def test_recommendation_matrix_penalizes_larger_drawdowns(tmp_path: Path):
    dq = pd.DataFrame(
        {
            "provider": ["LowDD", "HighDD"],
            "weighted_score": [80.0, 80.0],
        }
    )
    risk = pd.DataFrame(
        {
            "provider": ["LowDD", "HighDD"],
            "sharpe_ratio": [1.0, 1.0],
            "max_drawdown": [-0.10, -0.40],
        }
    )
    factor = pd.DataFrame(
        {
            "provider": ["LowDD", "HighDD"],
            "r_squared": [0.90, 0.90],
        }
    )

    out_csv = tmp_path / "recommendation_matrix.csv"
    out_md = tmp_path / "recommendation_matrix.md"
    reco = run_analysis._build_recommendation_matrix(dq, risk, factor, out_csv, out_md)
    scores = dict(zip(reco["provider"], reco["institutional_backtesting_score"]))
    assert scores["LowDD"] > scores["HighDD"]
    assert out_csv.exists()
    assert "| provider" in out_md.read_text(encoding="utf-8")


def test_executive_summary_reports_na_for_non_finite_scores(tmp_path: Path):
    dq = pd.DataFrame(
        {"provider": ["A", "B"], "weighted_score": [float("nan"), float("inf")]}
    )
    risk = pd.DataFrame({"provider": ["A"], "sharpe_ratio": [float("nan")]})
    reco = pd.DataFrame(
        {
            "provider": ["A", "B"],
            "research_prototyping_score": [float("nan"), float("-inf")],
            "institutional_backtesting_score": [1.0, 2.0],
            "corporate_actions_research_score": [float("nan"), float("nan")],
        }
    )
    out_md = tmp_path / "executive_summary.md"
    run_analysis._write_executive_summary(dq, risk, reco, out_md)
    text = out_md.read_text(encoding="utf-8")
    assert "Highest overall data-quality score: **N/A**" in text
    assert "Strongest risk-adjusted return (Sharpe): **N/A**" in text
    assert "Best for research prototyping: **N/A**" in text
    assert "Best for institutional backtesting: **B**" in text
    assert "Best for corporate actions research: **N/A**" in text


def test_pipeline_main_executes():
    run_analysis.main()
    root = Path(run_analysis.__file__).resolve().parent
    for rel in [
        "outputs/provider_data_quality_scorecard.csv",
        "outputs/provider_data_quality_scorecard.md",
        "outputs/provider_risk_metrics.csv",
        "outputs/factor_exposure_summary.csv",
        "outputs/scenario_sensitivity_analysis.csv",
        "outputs/recommendation_matrix.csv",
        "docs/recommendation_matrix.md",
        "docs/executive_summary.md",
    ]:
        target = root / rel
        assert target.exists() and target.stat().st_size > 0
