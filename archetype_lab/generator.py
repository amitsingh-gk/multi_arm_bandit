from typing import Dict, Optional, Set, Tuple
import numpy as np
import pandas as pd
from shared.archetype_schema import Archetype, NormalParams

Cell = Tuple[str, str, str]
Action = Tuple[int, int]

# V1 tracks eliminations in state['eliminated_arms'] (a dict), NOT as a grid column.
# This constant is kept for reference in extract_eliminated_and_best, which may need
# to inspect a grid column if the caller pre-marks rows; it is NOT used by allocate_actions.
ELIMINATED_COL = "is_eliminated"


def _draw_clipped(params: NormalParams, rng: np.random.Generator,
                  lo: float, hi: float = float("inf")) -> float:
    """Draw Normal(mean, std), clip to [lo, hi]. std=0 returns mean."""
    val = float(rng.normal(params.mean, params.std)) if params.std > 0 else float(params.mean)
    if val < lo:
        val = lo
    if val > hi:
        val = hi
    return val


def sample_daily_volumes(archetype: Archetype, rng: np.random.Generator) -> Dict[str, int]:
    """Two-step Normal draw: total -> signals_populated -> eligible.

    Volume drawn from Normal(mean, std), clipped >= 0 and rounded to int.
    Rates drawn from Normal(mean, std), clipped to [0, 1].
    """
    total = int(round(_draw_clipped(archetype.daily_total_requests, rng, lo=0.0)))
    p_sig = _draw_clipped(archetype.daily_signal_population_rate, rng, lo=0.0, hi=1.0)
    p_elig = _draw_clipped(archetype.daily_eligible_among_populated_rate, rng, lo=0.0, hi=1.0)
    sig_pop = int(round(total * p_sig))
    eligible = int(round(sig_pop * p_elig))
    return {"total": total, "sig_pop": sig_pop, "eligible": eligible}


def sample_cell_counts(
    archetype: Archetype, n_eligible: int, rng: np.random.Generator
) -> Dict[Cell, int]:
    """Multinomial over the 27 cells with the joint PMF as weights.

    Spec Section 4.3 (Layer 3): Allocate n_eligible requests across all 27 cells
    using a single multinomial draw with joint_cell_pmf as the probability weights.
    """
    cells = list(archetype.joint_cell_pmf.keys())
    probs = np.array([archetype.joint_cell_pmf[c] for c in cells])
    probs = probs / probs.sum()  # guard against numerical drift
    draws = rng.multinomial(n_eligible, probs)
    return dict(zip(cells, [int(x) for x in draws]))


def _action_token(v):
    """Preserve the literal string 'control'; coerce numeric tokens to int."""
    s = str(v).strip()
    return s if s == "control" else int(s)


def allocate_actions(
    cell_counts: Dict[Cell, int],
    grid: pd.DataFrame,
    eliminated: Set[Tuple[Cell, Action]],
    best_arm: Dict[Cell, Action],
    rng: np.random.Generator,
) -> Dict[Tuple[Cell, Action], int]:
    """Multinomial-allocate each cell's request count across actions using effective population_percentage.

    Effective shares = raw population_percentage with eliminated arms zeroed; their
    share is donated to the cell's best remaining arm. Raw population_percentage in
    the grid is never modified. Control rows participate in allocation just like
    treatment rows; V1 sets their population_percentage to control_population_percentage.
    """
    if "population_percentage" not in grid.columns:
        raise KeyError("grid is missing required 'population_percentage' column")

    out: Dict[Tuple[Cell, Action], int] = {}
    for cell, n in cell_counts.items():
        if n == 0:
            continue
        s1, s2, s3 = cell
        rows = grid[(grid["S1"] == s1) & (grid["S2"] == s2) & (grid["S3"] == s3)]
        if rows.empty:
            raise KeyError(f"cell {cell} has no rows in grid")

        actions = [
            (_action_token(a1), _action_token(a2))
            for a1, a2 in zip(rows["A1"].tolist(), rows["A2"].tolist())
        ]
        raw_sp = rows["population_percentage"].to_numpy(dtype=float)

        # Build effective sp: zero out eliminated, donate their share to best.
        effective = raw_sp.copy()
        donated = 0.0
        for i, action in enumerate(actions):
            if (cell, action) in eliminated:
                donated += effective[i]
                effective[i] = 0.0

        if donated > 0:
            best = best_arm.get(cell)
            best_idx: Optional[int] = None
            if best is not None and best in actions:
                idx = actions.index(best)
                if effective[idx] > 0.0:
                    best_idx = idx
            # Fallback: best_arm is itself eliminated (can happen post rule force-termination
            # if V1 had previously eliminated the rule's shipped winner). Donate to the
            # control arm, or to the first surviving treatment if control is also eliminated.
            if best_idx is None:
                control_action = ("control", "control")
                if control_action in actions:
                    ctrl_idx = actions.index(control_action)
                    if effective[ctrl_idx] > 0.0 or (cell, control_action) not in eliminated:
                        best_idx = ctrl_idx
                if best_idx is None:
                    survivors = [i for i, e in enumerate(effective) if e > 0.0]
                    if not survivors:
                        # Entire cell is dead — re-open control so traffic has somewhere to go.
                        ctrl_idx = actions.index(control_action) if control_action in actions else 0
                        effective[ctrl_idx] = 0.0  # will be set to donated below
                        best_idx = ctrl_idx
                    else:
                        best_idx = survivors[0]
            effective[best_idx] += donated

        if effective.sum() <= 0:
            raise ValueError(f"cell {cell} has all-zero effective sp")
        effective = effective / effective.sum()
        draws = rng.multinomial(n, effective)
        for action, k in zip(actions, draws):
            out[(cell, action)] = int(k)
    return out


def extract_eliminated_and_best(
    state: Dict[str, object],
) -> Tuple[Set[Tuple[Cell, Action]], Dict[Cell, Action]]:
    """Read V1's state and produce (eliminated_set, best_arm_per_cell).

    V1 tracks elimination in state['eliminated_arms']: signal_tuple -> set of arm_id
    tuples. state['best_arms'][signal_tuple] is a dict like {'A1': 0, 'A2': 1} or
    {'A1': 'control', 'A2': 'control'}. Control is a real 5th arm here — do not
    collapse it to (0, 0). V1 also doesn't eliminate the control arm; we still pass
    through anything it puts in eliminated_arms verbatim.

    Falls back to grid-based "highest CR among active arms" when best_arms is unset
    for a cell that has eliminations.
    """
    grid: pd.DataFrame = state["grid"]  # type: ignore
    action_names = state.get("action_names") or []
    v1_eliminated: Dict = state.get("eliminated_arms") or {}
    best_raw: Dict = state.get("best_arms") or {}

    eliminated: Set[Tuple[Cell, Action]] = set()
    for signal_tuple, arm_ids in v1_eliminated.items():
        if len(signal_tuple) != 3:
            continue
        cell: Cell = signal_tuple  # type: ignore
        for arm_id in arm_ids:
            if len(arm_id) != 2:
                continue
            eliminated.add((cell, (_action_token(arm_id[0]), _action_token(arm_id[1]))))

    best_arm: Dict[Cell, Action] = {}
    cells_with_elim = {c for (c, _) in eliminated}
    for cell in cells_with_elim:
        s1, s2, s3 = cell
        signal_tuple = cell
        if signal_tuple in best_raw:
            entry = best_raw[signal_tuple]
            if isinstance(entry, dict) and len(action_names) >= 2:
                a1_name, a2_name = action_names[0], action_names[1]
                if a1_name in entry and a2_name in entry:
                    best_arm[cell] = (
                        _action_token(entry[a1_name]),
                        _action_token(entry[a2_name]),
                    )
                    continue
            if isinstance(entry, tuple) and len(entry) == 2:
                best_arm[cell] = (_action_token(entry[0]), _action_token(entry[1]))
                continue

        # Fallback: highest CR among active arms in this cell.
        cell_rows = grid[
            (grid["S1"] == s1) & (grid["S2"] == s2) & (grid["S3"] == s3)
        ]
        share_col = "population_percentage"
        active_rows = cell_rows[
            pd.to_numeric(cell_rows[share_col], errors="coerce").fillna(0) > 0
        ]
        if active_rows.empty:
            active_rows = cell_rows  # last resort
        rank_col = "conversion_rate" if "conversion_rate" in active_rows.columns else share_col
        ranked = active_rows.sort_values(by=rank_col, ascending=False)
        top = ranked.iloc[0]
        best_arm[cell] = (_action_token(top["A1"]), _action_token(top["A2"]))

    return eliminated, best_arm


def sample_outcomes(
    archetype: Archetype,
    pair_counts: Dict[Tuple[Cell, Action], int],
    rng: np.random.Generator,
) -> Dict[Tuple[Cell, Action], Dict[str, object]]:
    """For each (cell, action), draw orders ~ Binomial(n, CR) and prepaid ~ Binomial(orders, prepaid_rate).

    Carries the SignalActionTruth's `historical_weight` through to the output for
    audit purposes. If n=0, emits a zero-filled dict without sampling.
    """
    out: Dict[Tuple[Cell, Action], Dict[str, object]] = {}
    for (cell, action), n in pair_counts.items():
        truth = archetype.signal_action_truth[(cell, action)]
        if n == 0:
            out[(cell, action)] = {
                "requests": 0, "orders": 0, "prepaid_orders": 0,
                "historical_weight": truth.historical_weight,
            }
            continue
        orders = int(rng.binomial(n, truth.cr))
        prepaid = int(rng.binomial(orders, truth.prepaid_rate)) if orders else 0
        out[(cell, action)] = {
            "requests": n, "orders": orders, "prepaid_orders": prepaid,
            "historical_weight": truth.historical_weight,
        }
    return out


class SimulatorGenerator:
    """Composes all five layers into a single step() method.

    Takes V1's MAB state (grid, eliminations, best arms) and returns one day's
    metrics_df + audit dict. Used to drive day-by-day experiments against the
    V1 baseline.
    """

    def __init__(self, archetype: Archetype, rng: np.random.Generator):
        self.archetype = archetype
        self.rng = rng

    def step(self, state: Dict[str, object]) -> Tuple[pd.DataFrame, Dict[str, int]]:
        """One simulation day: volumes -> cell allocations -> action allocations -> outcomes.

        Args:
            state: V1's MAB state dict with keys: grid (DataFrame), signal_names,
                   action_names, best_arms, eliminated_arms.

        Returns:
            (metrics_df, audit_dict):
              - metrics_df: DataFrame with columns S1, S2, S3, A1, A2, requests, orders,
                prepaid_orders, CR, Prepaid, historical_weight. Rows with requests=0 are omitted.
              - audit_dict: {"total", "sig_pop", "eligible"} counts from volumes layer.
        """
        grid = state["grid"]  # type: ignore
        eliminated, best_arm = extract_eliminated_and_best(state)
        vols = sample_daily_volumes(self.archetype, self.rng)
        cell_counts = sample_cell_counts(self.archetype, vols["eligible"], self.rng)
        pair_counts = allocate_actions(cell_counts, grid, eliminated, best_arm, self.rng)
        outcomes = sample_outcomes(self.archetype, pair_counts, self.rng)

        rows = []
        for (cell, action), o in outcomes.items():
            if o["requests"] == 0:
                continue
            rows.append({
                "S1": cell[0], "S2": cell[1], "S3": cell[2],
                "A1": action[0], "A2": action[1],
                "requests": o["requests"],
                "orders": o["orders"],
                "prepaid_orders": o["prepaid_orders"],
                "conversion_rate": o["orders"] / o["requests"] if o["requests"] else 0.0,
                "prepaid": o["prepaid_orders"] / o["orders"] if o["orders"] else 0.0,
                "historical_weight": o["historical_weight"],
            })
        return pd.DataFrame(rows), vols
