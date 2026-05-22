# TMC Archetype — Synthetic Data Design

**Status:** Spec for review (no code yet). Last revised 2026-05-01 against `new_signal_order.csv`.
**Merchant:** The Man Company (`merchant_id=22`).
**Source data:**
- `new_signal_order.csv` — 98,052 request-level rows, 2026-03-16 → 2026-03-30. Columns: `request_id`, `created_at`, `model_risk_flag`, `output_risk_flag`, `billing_phone_cdp` (populated for ~52% of rows), `ltv_processed`/`high_aov_perc_processed`/`high_discount_affinity_order_perc_processed`/`prepaid_perc_processed` (each pre-bucketed `low/medium/high`, populated for the same ~52%), and order-outcome fields (populated for ~44%). Supersedes the earlier `tmc_signals_orders.csv` extract, which had broken outcome columns and 99% null `*_processed` fields.
- `TMC_day_on_day_sig_action_convergence.csv` — 2,740 daily aggregate rows, 2026-03-17 → 2026-04-13 (single MAB v1 experiment, padded with zero-request days after convergence).

This spec defines how to generate synthetic data that reproduces TMC's behavior closely enough to drive offline convergence experiments. It is the first of five archetype specs; the structure here will be reused for the other four merchants.

---

## 1. Action semantics

| Code | Action | Description |
|---|---|---|
| `A1 = show_method_pricing` | binary | whether the payment-method pricing breakdown is shown to the user |
| `A2 = upi_preffered_panel` | binary | whether the UPI-preferred panel is shown |

Four action combinations: `(A1=0, A2=0)`, `(1, 0)`, `(0, 1)`, `(1, 1)`.

These names must be carried through the simulator output schema and any downstream report so a human reader can interpret arms without consulting the spec.

---

## 2. Signal semantics

| Code | Field in raw data | Type in raw | Used as |
|---|---|---|---|
| `S1` | `ltv_processed` | string `low/medium/high` (populated for ~52% of File 1 rows; only when CDP has prior-customer data) | normalized to `L/M/H` |
| `S2` | `prepaid_perc_processed` | string `low/medium/high` (same coverage) | normalized to `L/M/H` |
| `S3` | `model_risk_flag` | categorical `Low/Medium/High Risk` (100% populated) | mapped to `L/M/H` |

**File 1 already arrives pre-bucketed**, so we do not derive H/M/L thresholds. We trust the buckets directly.

**File 1's populated subset is biased on S1, so we do *not* fit the cell PMF or per-(cell, action) CRs from it.** Side-by-side marginals show why:

| Signal | File 1 populated (n=51,019) | File 2 eligible (n=21,642) |
|---|---|---|
| **S1** | H 55.0% / M 35.0% / L 10.0% | H 10.9% / M 20.7% / **L 68.4%** |
| S2 | L 44.5% / H 36.7% / M 18.8% | L 63.8% / H 24.0% / M 12.3% |
| S3 | L 63.3% / M 29.7% / H 7.0% | L 50.7% / M 41.6% / H 7.8% |

The S1 inversion is selection-effect: CDP only computes LTV for known repeat customers (who tilt high-LTV by definition); File 2's experiment cohort imputes `L` for first-time / no-history users. **File 2 remains the source of truth for cell membership and per-(cell, action) outcomes.** File 1 is used only for the upstream traffic funnel (Section 3.1 / Section 4).

**Empty-signal requests are out of scope for the simulator's eligible cohort.** The MAB v1 experiment filters them upstream; we do the same. They survive only as part of Layers 1–2 below (so we can model the funnel correctly).

---

## 3. The TMC archetype — what the data says

### 3.1 Traffic funnel (3-tier)

The funnel from inbound traffic to MAB-eligible has three tiers, not two. Counts on the 14-day overlap window (2026-03-17 → 2026-03-30, when both files have data):

| Tier | 14-day count | % of total | Interpretation |
|---|---|---|---|
| Total merchant requests | 90,254 | 100% | All inbound traffic to the merchant |
| **Signals populated** (CDP-joined; `*_processed` non-null) | **47,137** | **52.2%** | Customers we have history on — S1/S2 computable |
| **Experiment eligible** (in File 2) | **20,937** | **23.2%** | What actually entered the MAB |

Per-day rates of the two transitions, computed over the 14-day overlap:

| Transition | Mean | Std | CV | Range |
|---|---|---|---|---|
| `P(signals_populated \| total)` | **0.521** | 0.022 | **0.04** | [0.482, 0.561] |
| `P(eligible \| signals_populated)` | **0.430** | 0.145 | **0.34** | [0.221, 0.639] |

**The first transition is essentially flat** — every day, ~52% of total traffic has CDP data. **The second transition holds all the day-to-day variability** — a two-thirds spread in how much of the populated cohort actually reaches the experiment. The simulator must model both tiers; the variance lives in the second one.

### 3.2 Eligible cohort — signal distribution (request-weighted, from File 2)

Marginals:

| Signal | L | M | H |
|---|---|---|---|
| **S1 (ltv_processed)** | 68.4% | 20.7% | 10.9% |
| **S2 (prepaid_perc_processed)** | 63.8% | 12.3% | 24.0% |
| **S3 (model_risk_flag)** | 50.7% | 41.6% | 7.8% |

Joint cell distribution: all 27 cells observed. Top cell `(L, L, M)` = 29% of eligible traffic. Top 6 cells = 70%. Bottom 6 cells = <60 requests each across the full 15 days. Genuine long tail.

### 3.3 (Cell × action) sparsity at N=10

| Threshold | Pairs below | % of pairs | % of requests |
|---|---|---|---|
| **N < 10** | **13 / 108** | **12%** | **0.2%** |
| N < 20 | 29 / 108 | 27% | 1.2% |

`N=10` catches the worst-conditioned cells (<10 requests in 15 days) without re-routing meaningful traffic to the fallback path.

### 3.4 Outcome behavior

- Overall eligible-cohort CR: **25.4%** (5,308 orders / 20,937 eligible requests, from File 2).
- Prepaid rate among eligible orders: **99.5%** — saturated.
- Action-level CR spread (merchant-wide): 25.2% → 26.1% — **less than 1 pp across all four arms**.
- V1's `sp` allocation stayed in [0.22, 0.28] for the whole experiment — it never developed enough confidence to skew traffic.

This is the core of the archetype: **action lift is dwarfed by sampling noise, and the long tail concentrates the convergence pain.**

**Note on File 1 outcome columns.** `new_signal_order.csv` reports its own `order_placed`/`prepaid_order_placed` for ~44% of rows (those joined to the orders table), giving a 57.3% CR and 98.5% prepaid rate among orders. These differ from File 2's 25.4% / 99.5% because the denominators are not the same: File 1's denominator is "requests that joined an order record" (a stricter funnel slice), while File 2's denominator is "experiment-eligible requests" (impressions). Both views are internally consistent. **The simulator uses File 2's outcomes**, since the experiment cohort is what V1 actually saw and what convergence behavior is measured against. File 1's outcome columns are kept only for cross-validation and provenance — never for fitting truth.

(Historical note: the prior `tmc_signals_orders.csv` extract reported 0.83% CR and zero prepaid orders — both bogus. `new_signal_order.csv` corrects this. Specs and code should not reference the prior file.)

### 3.5 Daily volume (eligible cohort)

Mean 1,443 requests/day, std 711, **CV ≈ 0.49**. No clean day-of-week seasonality in the 15-day window. Daily CR mean 0.259, std 0.026 (~10% relative variability).

---

## 4. Generative recipe

For each simulated day `d ∈ [1, max_days]`:

### 4.1 Layer 1 — Total merchant request volume

Sample `total_d` by drawing one value with replacement from the empirical daily total-merchant-requests series (14 values from File 1, overlap window). Each simulated day is an independent draw. This non-parametric bootstrap preserves the actual shape, including the trend and the bottom-heavy days, without assuming a clean parametric form.

### 4.2 Layer 2 — Eligibility filter (two-step bootstrap)

The funnel from total traffic to MAB-eligible has two transitions; we bootstrap each independently because they have very different variance signatures (Section 3.1).

**Step 2a — signals-populated rate.** Sample `p_sig_d` with replacement from the empirical daily series of `signals_populated / total` (14 values, mean 0.521, std 0.022, range [0.482, 0.561]). Compute:

```
signals_populated_d = round(total_d × p_sig_d)
```

This rate is essentially flat day-to-day (CV ≈ 0.04); the bootstrap captures its small variability honestly without assuming it's exactly constant.

**Step 2b — eligible-among-populated rate.** Sample `p_elig_d` with replacement from the empirical daily series of `eligible / signals_populated` (14 values, mean 0.430, std 0.145, range [0.221, 0.639]). Compute:

```
eligible_d = round(signals_populated_d × p_elig_d)
```

This is where the day-to-day funnel variance lives (CV ≈ 0.34). Independent draws of `p_sig_d` and `p_elig_d` (and independence from `total_d`) are intentional — paired sampling across the 14-day window would over-fit relationships the evidence is too thin to support.

`eligible_d` is the count that enters the MAB and that Layers 3-5 operate on.

Record `total_d`, `signals_populated_d`, and `eligible_d` in the simulator's audit log so we can verify all three tiers reproduce the merchant's shape.

### 4.3 Layer 3 — Signal-cell assignment

For each of the `eligible_d` requests, sample its cell `(S1, S2, S3)` from the empirical *joint* distribution `P(S1, S2, S3)` over 27 cells. Joint counts come directly from File 2's per-cell `requests` totals, summed across the experiment.

We sample from the joint, not from per-signal marginals × independence assumption — this preserves the (likely) correlation between S1 (LTV) and S2 (prepaid history), which marginal sampling would erase.

### 4.4 Layer 4 — Action assignment (static sp with elimination redirect)

The simulator allocates each cell's eligible requests across the four actions using an **effective sp** computed daily from V1's static-sp grid plus V1's current elimination state. Raw `sp` values in `state['grid']` are frozen at experiment init and **never** modified — neither by V1 nor by the simulator.

Procedure per cell, per day:

1. Read raw `sp` for the cell's 4 (cell, action) rows from `state['grid']` (unchanging init-time values).
2. For each arm V1 has flagged as eliminated, set its effective sp to 0 and accumulate its raw sp into `donated_share`.
3. Find the cell's **best remaining arm** — `state['best_arms'][cell]` if populated, else the active arm with the highest cumulative CR (computed from grid totals).
4. Add `donated_share` to the best remaining arm's effective sp.
5. Multinomial-allocate the cell's request count across the 4 effective sp values.

If a cell has no eliminations, effective sp == raw sp and step 4 is a no-op. If three of four arms are eliminated, the survivor receives 100% of the cell's traffic.

V1 never picks per-request actions; it provides (a) the static sp grid, (b) elimination flags, and (c) best-arm pointers, all of which the simulator reads each day to compute effective sp.

### 4.5 Layer 5 — Outcome generation

Each request, given its `(cell, action)` pair, gets an outcome drawn from a (CR, prepaid_rate) ground truth.

Ground-truth determination, per `(cell, action)` pair:

```
if total_requests_in_pair >= 10:   # historical
    truth_CR             = empirical CR for this (cell, action)
    truth_prepaid_rate   = empirical prepaid_orders / orders for this (cell, action)
    source               = "historical"
else:                              # fallback
    truth_CR             = merchant-wide CR for this action across all cells
    truth_prepaid_rate   = merchant-wide prepaid rate for this action across all cells
    source               = "fallback"
```

Sampling per request:
- `converted ~ Bernoulli(truth_CR)`
- if `converted`, `prepaid ~ Bernoulli(truth_prepaid_rate)`; else `prepaid = 0`.

Truth is **fixed for the duration of one simulation run** (per the simulator design doc default). Run-to-run variability — if we ever want it — comes from re-fitting a Beta posterior centered on the empirical mean, deferred to a later phase.

### 4.6 Audit trail

Every emitted request row carries:
- `cell = (S1, S2, S3)`
- `action = (A1, A2)` with action names resolvable to `show_method_pricing` and `upi_preffered_panel`
- `truth_source ∈ {"historical", "fallback"}` for the `(cell, action)` it was drawn from
- The request's own outcome (`converted`, `prepaid`)

This makes any surprising experiment result auditable back to whether it was driven by historical data or by the merchant-wide fallback.

---

## 5. What we explicitly do NOT model (for this archetype)

- **Day-of-week or holiday seasonality** — 15 days is too short to fit reliably; bootstrap captures the observed variance.
- **Time-varying truth** — truth is fixed per run.
- **Promo / campaign shocks** — out of scope.
- **Re-fitting cell PMF or CRs from File 1's populated subset** — that subset is biased on S1 (Section 2); File 2 is the source of truth for cell membership and outcomes.
- **The post-experiment zero-request padding (2026-04-03 → 2026-04-13)** — these are not real days; the experiment ended on 2026-03-31.

---

## 6. Archetype object — what gets persisted

When this spec is implemented, fitting TMC produces a serializable archetype object containing:

| Field | Shape | Source |
|---|---|---|
| `merchant_id` | int (22) | constant |
| `merchant_name` | str ("The Man Company") | constant |
| `daily_total_requests` | array, length 14 | File 1 daily counts (overlap window) |
| `daily_signal_population_rate` | array, length 14 | per-day `signals_populated / total` (Section 4.2 step 2a) |
| `daily_eligible_among_populated_rate` | array, length 14 | per-day `eligible / signals_populated` (Section 4.2 step 2b) |
| `joint_cell_pmf` | dict `{(S1,S2,S3): prob}`, 27 entries | File 2 per-cell request totals, normalized |
| `cell_action_truth` | dict `{(cell, action): {CR, prepaid_rate, n_requests, source}}`, 108 entries | File 2 per-(cell, action) totals; `source` from N=10 rule |
| `merchant_wide_action_truth` | dict `{action: {CR, prepaid_rate}}`, 4 entries | used as fallback for sparse pairs |
| `provenance` | dict | overlap window dates, file paths, fit timestamp, N threshold used |

This object is what later phases (Phase 2/3 experiments) load and pass to the simulator.

---

## 7. Sanity checks the implementation must pass before being trusted

A simulator run on the TMC archetype, replayed with V1 unchanged for 15 simulated days, must:

1. **Funnel fidelity (3-tier).** Daily-mean total merchant requests within ±10% of empirical 6,447. Daily-mean signals-populated count within ±10% of empirical 3,367. Daily-mean eligible requests within ±15% of empirical 1,495. The CV of the second-step rate (`eligible / signals_populated`) within ±0.10 of empirical 0.34 — i.e., the simulator preserves where the day-to-day funnel noise lives.
2. **Cell distribution fidelity.** Top-6-cell share within ±5 pp of empirical 70%. All 27 cells touched at least once over the 15 days.
3. **CR fidelity.** Aggregate eligible-cohort CR within ±2 pp of empirical 25.4% (so 23.4%–27.4%). Per-action CR spread within ±1.5 pp of empirical (i.e., the actions remain near-indistinguishable, as in real data).
4. **Sparsity tagging fidelity.** Roughly 12% of `(cell, action)` slots used `truth_source="fallback"` — matches the data.
5. **Static-sp invariant + elimination redirect.** Two parts:
   - `state['grid']['sp']` array on the final simulated day is **element-wise equal** to its value on Day 1 (zero floating-point drift). Catches any code path that accidentally writes to the grid.
   - For every (cell, action) V1 has flagged as eliminated by the final day, the simulator's per-day audit log shows **zero requests routed to that arm from the day after elimination onward**, and the cell's best-remaining-arm receipts on those days exceed its raw-sp share by an amount consistent with the donation accounting (the eliminated arm's raw sp).

These criteria are deliberately loose: the archetype is meant to be *believable*, not pixel-perfect. The `simulator-design-reviewer` agent should be dispatched against the implementation before this archetype is used to make any Phase-2 decision.

---

## 8. Open items deferred until implementation

- Random seed convention (per run, exposed in archetype object).
- Whether to expose the archetype object as a Python dataclass, a JSON blob, or both.
- How multiple archetypes (TMC + the four to come) are registered and selected at simulator-init time.
- Where the archetype-fitting code lives in `MAB_V2/simulator/` (this spec defines what it must produce, not file structure).

These shake out during implementation, not now.
