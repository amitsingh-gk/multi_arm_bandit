from simulator.fitting import fit_archetype
from simulator.runner import run_simulation


def test_run_simulation_5_days(signals_csv, experiment_csv, spg_csv, tmc_flag_meanings):
    arch = fit_archetype(22, "The Man Company", signals_csv, experiment_csv, tmc_flag_meanings)
    result = run_simulation(arch, max_days=5, seed=42, spg_path=spg_csv)
    assert result["days_run"] == 5 or result["status"] == "completed"
    assert len(result["audit_log"]) == result["days_run"]
    assert all("eligible" in d for d in result["audit_log"])
    assert all("metrics_df_rows" in d for d in result["audit_log"])

    grid = result["final_state"]["grid"]
    # 27 cells × 5 arms (4 treatment + 1 control) = 135 rows.
    assert len(grid) == 27 * 5
    assert (grid["A1"] == "control").sum() == 27
    assert (grid["A2"] == "control").sum() == 27

    # Day-1 grid was sourced from prod SPG: prod-aligned flag_meanings should be present.
    fm_values = grid["flag_meanings"].dropna().astype(str)
    assert any("high_aov_perc_processed" in v for v in fm_values), (
        "expected prod-aligned flag_meanings (S1=high_aov_perc_processed) in grid"
    )
