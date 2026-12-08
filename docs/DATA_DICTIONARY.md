# Data dictionary

The pipeline layers are raw → bronze → silver → gold. The SQL behind each table is in [`sql/silver`](../sql/silver) and [`sql/gold`](../sql/gold), and each file's header comment gives the exact rules. Row counts are in [MAPPING_COVERAGE.md](MAPPING_COVERAGE.md). The Exportable column says whether a table, or aggregates of it, may leave `data/` (see [GOVERNANCE.md](GOVERNANCE.md)).

> **Domain note:** a *formulary* is a plan's list of covered drugs. Each drug is assigned to a cost-sharing *tier* and may carry restrictions:
> - *Prior authorization (PA):* the prescriber must get the plan's approval first.
> - *Step therapy (ST):* the patient must try a cheaper drug first.
> - *Quantity limit (QL):* a cap on how much the plan covers per fill.
>
> These are the "access barriers" a hub's benefits-verification and PA teams work through every day.

## Gold tables

| Table | Grain (unique key) | Track | Exportable |
|---|---|---|---|
| `person_drug_episodes` | MEPS panel × person × ingredient | A | **No** (person-level) |
| `person_drug_adherence` | MEPS panel × person × ingredient (continuing users) | A | **No** (person-level) |
| `person_drug_years` | MEPS data year × person × ingredient | A | **No** (person-level) |
| `plan_drug_access` | SPUF release quarter × formulary × ingredient | B | Yes |
| `formulary_quarter` | SPUF release quarter × formulary | B | Yes |
| `prescriber_drug_volume` | year × NPI × ingredient | B | Yes (public CMS data; README doesn't name clinicians) |
| `county_access_context` | county FIPS × SPUF release quarter | B | Yes |
| `class_profile` (Phase 3b; exported as `docs/figures/p3b_class_profile_meps.csv` and `p3b_class_access_cms.csv`, not a DuckDB table) | drug class × population × period × metric (MEPS); drug class × metric × weighting (CMS) | A + B aggregates, built separately | Yes, through the export gate |

### `person_drug_episodes` (L1 persistence, L1b switching)

Each row is one person's use of one ingredient within one MEPS panel (rounds 1–5, about 2 years). The L1 modelling population is `new_start = 1 AND is_chronic = 1 AND non_persistent IS NOT NULL`.

| Column | Meaning |
|---|---|
| `panel`, `dupersid`, `ingredient_key` | Key. `ingredient_key` is the IN RxCUIs joined with "+" in ascending order, so a combination product is its own unit |
| `multum_l1/l2/l3` (+ `_name`), `atc4`, `route_group`, `is_chronic` | Drug attributes from `ingredient_class` |
| `first_round`, `last_round`, `n_rounds_with_fill`, `n_fills` | Rounds with a purchase of the ingredient |
| `new_start` | 1 = first purchase in round 2 or 3, the person was in scope in round 1 (a washout with no purchase), and the reported start year, if any, is not before the panel start |
| `non_persistent` | 1 = no purchase in any later round. NULL = no follow-up, because the person was out of scope after the first round |
| `outcome` | `persistent`, `switched_within_class`, `switched_across_class` or `discontinued` (PLAN §5, L1b) |
| `within_class_switch`, `within_class_switch_later`, `across_class_switch` | Switch flags. `_later` excludes switches that started in the same round |
| `index_ccsr` | A CCSR condition linked to the index purchases, used for switch rates by disease |
| `rounds_to_last_fill`, `rounds_followed` | Discrete-time survival inputs (interval-censored) |
| `start_month`, `last_fill_round_end_month`, `followup_end_month` | Months counted as year × 12 + month − 1, from the round dates; `start_month` is refined by the reported start month when it falls inside the round |
| `index_oop`, `index_total_paid`, `index_days_supply`, `index_oop_per_30d`, `index_oop_share`, `index_branded`, `index_*_paid` | Index-round purchases (nominal dollars) |
| `age_baseline` … `health_baseline` | Round 1 / year 1 characteristics from the longitudinal file |
| `longwt`, `varstr`, `varpsu`, `stra9624`, `psu9624` | 2-year weight, panel design variables, and pooled-variance strata/PSU |

### `person_drug_adherence` (L2 adherence, primary since Phase 3)

Continuing users of a chronic ingredient. The person was in scope for all 5 rounds, bought the ingredient in round 1 **and** round 5, made ≥ 3 fills, and has no missing days supplied. The window runs from round 1 start to round 5 end (about 24 months; 25–27 for panel 24).

| Column | Meaning |
|---|---|
| `panel`, `dupersid`, `ingredient_key` | Key |
| `n_fills`, `days_supplied`, `days_at_risk`, `any_days_imputed`, `any_ahrq_imputed_payment` | Fills over the window, and data-quality flags |
| `dsr`, `low_adherence` | min(1, days supplied ÷ days in window); `low_adherence` = DSR < 0.8. An MPR-style proxy, not PDC |
| `oop`, `total_paid`, `oop_share`, `oop_per_30d`, `cost_per_30d` | Panel totals. The per-30-day measures divide by days supplied, so they are **not** used as L2 features (PLAN §11) |
| `any_branded`, `any_mail_order`, `any_medicare_paid`, `any_medicaid_paid`, `any_private_paid` | Product and payer flags |
| `n_chronic_ingredients` | Chronic ingredients the person filled in the panel (polypharmacy) |
| `age_baseline` … `health_baseline`, `longwt`, `varstr`, `varpsu`, `stra9624`, `psu9624` | Baseline characteristics and design variables, as in `person_drug_episodes` |

### `person_drug_years` (annual adherence, descriptive; L3 cost burden)

| Column | Meaning |
|---|---|
| `data_year`, `dupersid`, `ingredient_key` | Key |
| `n_fills`, `days_supplied`, `n_missing_days`, `any_days_imputed`, `any_ahrq_imputed_payment` | Fill counts and data-quality flags |
| `days_at_risk` | From the reported start month if the person started the drug that year, otherwise from January 1 |
| `dsr`, `low_adherence` | min(1, days supplied ÷ days at risk). `low_adherence` = DSR < 0.8, set only with ≥ 2 fills and no missing days. **This is a proxy, not PDC** (no fill dates) |
| `oop`, `total_paid`, `oop_share`, `high_oop_share`, `oop_per_30d` | `high_oop_share` = the person paid ≥ 50% of the total (decision D3) |
| `age` … `n_conditions`, `perwt`, `varstr`, `varpsu` | Person-year covariates and design variables (FYC) |

### `plan_drug_access`

| Column | Meaning |
|---|---|
| `release_quarter`, `contract_year`, `formulary_id`, `ingredient_key` | Key. A Q4 release already describes the next `contract_year` |
| `n_rxcui`, `tier_min`, `tier_max` | Listed versions of the ingredient and their tiers |
| `pa_any/pa_all`, `st_any/st_all`, `ql_any/ql_all` | `_all` = every listed version is restricted, so the patient can't avoid the restriction |
| `n_plans`, `n_pdp_plans`, `n_mapd_plans`, `enrollment` | Plans using the formulary and their CPSC enrollment, which is the weight for decision D6 |
| `share_specialty_tier`, `share_coinsurance`, `median_copay`, `median_coinsurance`, `share_deductible_applies` | Cost sharing on the ingredient's lowest tier, for a 30-day retail fill in the initial coverage phase, across that formulary's plans |
| `drug_cost_per_30d`, `est_oop_30d` | National Part D cost per 30-day fill, and the estimated patient cost (copay, or coinsurance × cost) |
| `avg_network_pharmacies` | Mean pharmacy-network size of the formulary's plans |

Only formularies that list an ingredient have a row for it. For "share of beneficiaries facing PA" in a class, use `formulary_quarter` as the denominator, so that non-covering formularies count too.

### `formulary_quarter`

Formulary × quarter. Columns: `n_plans` (also split into PDP and MA-PD counts), `enrollment`, `n_plans_no_enrollment`, `avg_premium`, `avg_deductible`, `avg_network_pharmacies` and `avg_preferred_pharmacies`. Enrollment is missing for 2019 Q1–Q3, because CPSC files start in February 2020.

### `prescriber_drug_volume`

NPI × ingredient × year, with `claims`, `fills_30d`, `days_supply`, `drug_cost`, `benes_upper`, `claims_65plus` and `claims_brand_name`, plus prescriber `specialty`, `state`, `zip5` and `ruca`, and the drug's class. `benes_upper` sums beneficiaries across the brand rows of one ingredient, so it's an upper bound. Rows with `ingredient_key` NULL are names that couldn't be mapped; they're kept so coverage can be measured.

### `county_access_context`

County × quarter:
- **Plan supply:** `n_plans`, `n_pdp_plans`, `n_mapd_plans`, `n_formularies`, `n_contracts`, `min_pdp_premium`, `avg_network_pharmacies`.
- **Enrollment:** `partd_enrollment`, `n_suppressed_cells`, `partd_enrollment_per_65plus`.
- **SVI 2022:** `svi_overall` and the four theme percentile ranks, plus population shares.
- **Primary-care shortage areas:** `n_primary_care_hpsa`, `max_hpsa_score`, `geographic_hpsa`, `whole_county_hpsa`.

This table is **never joined to MEPS persons**.

## Phase 3b class-level exports

Built by `uv run saa classes run` (`src/saa/classes/`). MEPS and CMS aggregates are computed in separate modules and meet only at the class level.

| File (`docs/figures/`) | Grain | Contents |
|---|---|---|
| `p3b_class_profile_meps.csv` | population (all / medicare) × period (2019–2024 / excl. 2020) × class × metric | Survey-weighted estimate, SE, RSE, `n_unweighted`, `n_persons`, `reliable` (n ≥ 100 and RSE ≤ 30%). Metrics: persistence, switched_within, switched_across, discontinued, switch_share, median_months_on_drug, low_adherence, dsr, OOP per fill / per 30d, OOP share, high OOP share, brand share, mail order, payer mix |
| `p3b_class_access_cms.csv` | class × metric × weighting (enrollment / unweighted) | Part D PA, ST, QL, mean tier, specialty-tier share, estimated OOP/30d, coverage; claims-weighted over the class's ingredients, contract years 2019–2024 |
| `p3b_outcomes_by_condition.csv` | CCSR category | Persistent / switched / discontinued shares of new starts |
| `p3b_correlations_{medicare,all}.csv` | metric pair | Spearman rho, bootstrap 95% CI, p, BH q, number of classes |
| `p3b_cost_sensitivity.csv` | class | Δ persistence per +$10 OOP/30d with 90% interval, rank median and interval, P(top 5) |
| `p3b_clusters.csv` | class | Cluster and archetype descriptor |
| `p3b_hypotheses.csv` | hypothesis × variant | H1–H4 estimates and verdicts |
| `p3b_within_person_{summary,pairs}.csv` | summary / class pair | Exchangeable correlation; phi for common class pairs |
| `p3b_sensitivity_2020.csv` | metric | Rank agreement of class estimates with and without 2020 |

## Phase 4 causal exports

Built by `uv run saa causal run` (`src/saa/causal/`). The affordability files come from MEPS alone; the access files from CMS alone.

| File (`docs/figures/`) | Grain | Contents |
|---|---|---|
| `p4_affordability_summary.csv` | one row | DML average effect (theta per log unit, persistence points per +$10), robustness values, forest summary and calibration test, class-equality test |
| `p4_affordability_by_group.csv` | dimension (class / insurance / income / age band) × group | Group effect, points per +$10, median OOP, share above $10, copay-cap scenario (kept per 1,000) with interval, BH q |
| `p4_affordability_sensitivity.csv` | variant | Excluding 2020, no imputed days, positivity trims, Phase 3 control set, survey-weighted, two placebos |
| `p4_affordability_ovb.csv`, `p4_affordability_ovb_benchmarks.csv` | confounder strength / benchmark | Omitted-variable bias bounds and bias-adjusted CIs; benchmark strengths (cy2, cd2) |
| `p4_affordability_forest_by_class.csv` | class | Mean and SD of causal-forest effects next to the DML class effect |
| `p4_access_twfe.csv` | variant × outcome × term | PA / ST share coefficients, % change per +10 points, CIs (clustered by ingredient) |
| `p4_access_event_study.csv` | direction × sample × outcome × event year | Stacked event-study coefficients |
| `p4_access_events.csv` | ingredient | National PA share before and after each event; `n_unweighted` = the ingredient's panel claims |
| `p4_access_panel_info.csv` | one row | Panel size and within-cell variation in PA share |

The access panel itself (ingredient × state × year) is rebuilt in memory on every run and not stored.

## Phase 5 prioritization exports

Built by `uv run saa prioritize run` (`src/saa/optimize/`), from CMS data only. AFS = Σ weight × z-score of each component, with means and SDs from contract year 2024 (0 = the average formulary-drug pair in 2024; units = SD). *Barrier* = share of enrollees whose formulary requires PA or step therapy on every version of the drug. Patient counts are Part D beneficiary-drug pairs from 2024 prescriber data (suppressed counts under 11 taken as 5).

| File | Grain | Contents |
|---|---|---|
| `docs/figures/p5_afs_weights.csv` | component | Reference mean and SD, PC1 loading, PCA and equal weights, PC1 variance share |
| `docs/figures/p5_afs_class_year.csv` | drug class × contract year | Claims-weighted AFS (PCA and equal weight), barrier share, specialty claims share, number of ingredients |
| `docs/figures/p5_afs_specialty_top.csv` | ingredient | The 25 highest-AFS specialty drugs (specialty tier for ≥ 50% of enrollees in 2024) |
| `docs/figures/p5_afs_by_svi_decile.csv` | contract year × SVI decile | Enrollment-weighted county AFS (all drugs, specialty drugs) and specialty barrier share |
| `docs/figures/p5_early_warning_ingredients.csv`, `_specialty.csv`, `_classes.csv`, `_states.csv` | ingredient / class / state | 2024 patients, barrier share in 2024 and 2026, patients newly facing and no longer facing a restriction, net change |
| `docs/figures/p5_flagged_prescribers_by_specialty.csv` | prescriber specialty | Prescribers with ≥ 50 specialty claims, number flagged (top 10% by patients facing a barrier), patients. Counts only, no NPIs |
| `docs/figures/p5_frm_scenarios.csv` | plan × headcount | Optimizer status, FRMs and visits used, prescribers and patients covered, barrier share, patients helped at 5/10/20% uplift, gain over the top-volume baseline, greedy lower bound |
| `docs/figures/p5_frm_allocation_by_state.csv` | plan × state (100 FRMs) | FRMs and prescribers covered per state; states with < 11 covered prescribers folded into 'other states' |
| `powerbi/data/afs_county.csv` | contract year (2024, 2026) × county | Part D enrollment, number of formularies, AFS (all, specialty), specialty barrier share, SVI, whole-county HPSA |

Kept in the data directory only (`prioritize/`): ingredient × year and state × ingredient AFS tables, and the prescriber-level scores (by NPI).

## Phase 6 monitoring exports

Built by `uv run saa monitor run` (`src/saa/monitoring/`). Model metrics come from MEPS alone and are unweighted, on the test panel; formulary drift comes from CMS alone. PSI bands: < 0.10 stable, 0.10–0.25 moderate, > 0.25 major.

| File (`docs/figures/`) | Grain | Contents |
|---|---|---|
| `p6_fairness_subgroups.csv` | label × dimension × group | n, events, base rate, mean risk, observed / expected, AUROC with person-bootstrap CI (n ≥ 100 only), flagged share, TPR, FPR, PPV and reach vs need at a top-20% cut-off |
| `p6_fairness_gaps.csv` | label × dimension | Largest between-group gap in AUROC, observed / expected, TPR and reach vs need (groups with n ≥ 100), and the lowest group |
| `p6_fairness_quota.csv` | label × dimension × rule | Global cut-off vs within-group top 20%: events caught and TPR range |
| `p6_drift_meps_panels.csv` | label × panel × feature | PSI of each model input and the risk score vs the pooled training panels |
| `p6_calibration_by_panel.csv` | label × panel | Observed and predicted event rate and their ratio |
| `p6_drift_formulary.csv` | SPUF release quarter × feature | Enrollment-weighted PSI vs 2019Q4, vs the previous quarter and vs 2024Q3 (the AFS reference) |
| `p6_formulary_trend.csv` | SPUF release quarter | Enrollment-weighted share of enrollee-drug pairs with PA / ST / QL on every version and with lowest tier ≥ 4 |

## Phase 7 Power BI exports

Built by `uv run saa powerbi export` (`src/saa/powerbi/export.py`) into `powerbi/data/`. Tables, keys, relationships and DAX measures are in [MODEL_SPEC.md](MODEL_SPEC.md). New tables: `dim_ingredient`, `dim_class`, `dim_state`, `fact_ingredient_year` and `fact_state_ingredient` (state × drug: 2024 volume, barrier and AFS in 2024 and 2026, patients newly or no longer facing a restriction, and enrollment weights). The other `fact_*` files are copies of the gated Phase 3–6 tables under Power BI names.

## Silver tables (selected)

| Table | Grain | Notes |
|---|---|---|
| `meps_purchase` | MEPS purchase | Reserved codes → NULL. NDC → RxCUI → ingredient, with a generic-name fallback (`map_method`). Days supplied are imputed when −8 (`days_source` = person, ndc or ingredient) |
| `meps_purchase_condition` | purchase × condition | Condition-event link (`EVENTYPE` 8), with CCSR and ICD-10 |
| `meps_person_year`, `meps_person_panel`, `meps_person_round` | person-year, person-panel, person-panel-round | FYC, longitudinal file, round dates and in-scope flags |
| `ingredient_class` | ingredient key | Drug dictionary: modal Multum class, ATC4, route, and chronic flags (clinical list in `src/saa/reference/chronic_classes.csv` **and** empirical rule). No person data |
| `formulary_drug` | quarter × formulary × RxCUI | Typed formulary entries with ingredient key |
| `plan_quarter`, `plan_county`, `plan_tier_cost`, `plan_network` | plan-quarter (and county / tier) | SPUF plan files. PDPs are expanded to the counties in their region |
| `cpsc_enrollment` | quarter × contract-plan × county | Q1–Q3 use Feb/May/Aug of the same year; Q4 uses the following February. `*` → NULL (`suppressed`) |
| `ssa_fips` | SSA county code | SSA → FIPS crosswalk built from CPSC |
| `ingredient_cost_30d` | year × ingredient | National Part D cost per 30-day fill |
| `prescriber_drug`, `prescriber` | year × NPI (× ingredient) | Typed CMS prescriber files |
| `county_area` | county FIPS | SVI 2022 + HRSA HPSA (designated or proposed for withdrawal) |

Reference tables in `silver/ref/` are `ndc_rxcui`, `rxcui_concept`, `name_ingredient`, `ingredient_atc`, `ingredient` and `multum_class`. They're built from RxNav (cached responses in `raw/rxnav/cache.sqlite`) and the MEPS value labels.
