# Power BI model spec

A semantic model and report built on the CSVs in `powerbi/data/`. `uv run saa powerbi export` regenerates them from the Phase 5 outputs and the gated aggregates in `docs/figures/`. Every file passes the small-cell gate (`n_unweighted` ≥ 11, no person IDs, no NPIs), and pytest re-checks them.

The model has two halves that never mix, following the MEPS data use agreement (GOVERNANCE.md):
- **Access (CMS):** Part D formularies, enrollment and prescriber volume, at drug × state × contract-year grain.
- **Patients (MEPS):** survey aggregates and model performance, at drug-class or subgroup grain.

They connect only through `dim_class`, so a visual can put a class's formulary friction next to its MEPS persistence. No table combines MEPS and CMS rows.

## Loading

Get Data → Folder → `powerbi/data`, or one Text/CSV source per file. In Power Query, set these types:
- **Text:** `state_fips`, `ingredient_key`, `fips`.
- **Whole number:** `contract_year`, `yr`, `headcount`.
- **Decimal:** all rates and scores.

Rename `afs_county.yr` to `contract_year` so it matches the other facts.

## Tables

| Table | Grain | Key columns | Main columns |
|---|---|---|---|
| `dim_ingredient` | ingredient (1,313) | `ingredient_key` | name, `drug_class`, `is_chronic`, `is_specialty` (specialty tier for ≥ 50% of enrollees in 2024), 2024 claims and patients |
| `dim_class` | drug class (89) | `drug_class` | ingredients, 2024 claims, specialty ingredients, MEPS archetype (Phase 3b clusters; blank if not profiled) |
| `dim_state` | state (50 + DC) | `state_fips` | postal code, counties, Part D enrollment |
| `fact_ingredient_year` | ingredient × contract year 2020–2026 | `ingredient_key`, `contract_year` | `afs`, `afs_eq`, `barrier`, `specialty_share`, `n_formularies` |
| `fact_state_ingredient` | state × ingredient | `state_fips`, `ingredient_key` | `afs_2024`, `afs_2026`, `barrier_2024`, `barrier_2026`, 2024 claims / patients / prescribers, `newly_facing`, `no_longer_facing`, `enr_listing_2024`, `enr_listing_2026` (Part D enrollment in plans listing the drug: the weights for barrier shares) |
| `afs_county` | county × contract year (2024, 2026) | `fips`, `contract_year` | Part D enrollment, AFS (all, specialty), specialty barrier, SVI, HPSA |
| `fact_class_year` | class × contract year | `drug_class`, `yr` | claims-weighted AFS, barrier, specialty claims share |
| `fact_formulary_trend` | SPUF release quarter | `release_quarter` | enrollment-weighted share with PA / ST / QL on every version, tier ≥ 4 |
| `fact_early_warning_state` | state | `state_fips` | patients, newly / no longer facing a restriction, barrier 2024 → 2026 |
| `fact_frm_scenarios` | plan × headcount | `plan`, `headcount` | prescribers and patients covered, barrier patients, patients helped at 5/10/20% uplift, gain vs baseline |
| `fact_frm_allocation` | plan × state (100 FRMs) | `plan`, `state_fips` | FRMs, prescribers covered |
| `fact_prescriber_flags` | prescriber specialty | `specialty` | prescribers, flagged (top 10%), patients, barrier patients |
| `fact_meps_class_profile` | population × period × class × metric (long) | `drug_class`, `metric` | survey-weighted `estimate`, `se`, `rse`, `reliable` |
| `fact_meps_affordability` | dimension × group | `dimension`, `group` | persistence points per +$10 OOP, CI, copay-cap scenario |
| `fact_model_metrics` | label × model × split | `label`, `model`, `split` | AUROC, AUPRC, Brier, calibration, lift |
| `fact_model_subgroups` | label × dimension × group | `label`, `dimension`, `group` | AUROC with CI, observed / expected, flagged share, TPR, PPV, reach vs need |

## Relationships

All are one-to-many, single direction, from dimension to fact.

```
dim_class[drug_class]           1 ─* dim_ingredient[drug_class]
dim_class[drug_class]           1 ─* fact_class_year[drug_class]
dim_class[drug_class]           1 ─* fact_meps_class_profile[drug_class]
dim_ingredient[ingredient_key]  1 ─* fact_ingredient_year[ingredient_key]
dim_ingredient[ingredient_key]  1 ─* fact_state_ingredient[ingredient_key]
dim_state[state_fips]           1 ─* fact_state_ingredient[state_fips]
dim_state[state_fips]           1 ─* fact_early_warning_state[state_fips]
dim_state[state_fips]           1 ─* fact_frm_allocation[state_fips]
dim_state[state]                1 ─* afs_county[state]
```

- **`dim_class` → `dim_ingredient`:** this is a snowflake. Class slicers filter ingredient facts through it.
- **`fact_frm_allocation`:** may contain an `other states` row with a blank `state_fips`, which holds the small states folded together by the gate. Keep the relationship's referential integrity off.
- **No relationship:** `fact_model_*`, `fact_meps_affordability`, `fact_frm_scenarios`, `fact_formulary_trend` and `fact_prescriber_flags` are standalone. Use them on their own report pages.

## Measures

Put measures in a `_Measures` table. Formats are given after each name.

### Access friction

```DAX
-- Enrollment-weighted share of enrollee-drug pairs facing PA or step therapy on every version
Barrier share (2024) :=                                         -- 0.0%
DIVIDE ( SUMX ( fact_state_ingredient, fact_state_ingredient[barrier_2024] * fact_state_ingredient[enr_listing_2024] ),
         SUM ( fact_state_ingredient[enr_listing_2024] ) )

Barrier share (2026) :=                                         -- 0.0%
DIVIDE ( SUMX ( fact_state_ingredient, fact_state_ingredient[barrier_2026] * fact_state_ingredient[enr_listing_2026] ),
         SUM ( fact_state_ingredient[enr_listing_2026] ) )

Barrier change (pts) := ( [Barrier share (2026)] - [Barrier share (2024)] ) * 100   -- 0.0

-- Access Friction Score, weighted by 2024 claims (same weighting as PRIORITIZATION.md)
AFS (claims-weighted) :=                                        -- 0.000
VAR t = ADDCOLUMNS ( fact_ingredient_year, "w", RELATED ( dim_ingredient[claims_2024] ) )
RETURN DIVIDE ( SUMX ( t, fact_ingredient_year[afs] * [w] ), SUMX ( t, [w] ) )

AFS equal-weight (claims-weighted) :=                           -- 0.000
VAR t = ADDCOLUMNS ( fact_ingredient_year, "w", RELATED ( dim_ingredient[claims_2024] ) )
RETURN DIVIDE ( SUMX ( t, fact_ingredient_year[afs_eq] * [w] ), SUMX ( t, [w] ) )

AFS change vs 2024 :=                                           -- +0.000;-0.000
[AFS (claims-weighted)]
    - CALCULATE ( [AFS (claims-weighted)], fact_ingredient_year[contract_year] = 2024 )
```

### Early warning

```DAX
Patients (2024) := SUM ( fact_state_ingredient[patients_2024] )                 -- #,0
Patients newly facing a restriction := SUM ( fact_state_ingredient[newly_facing] )        -- #,0
Patients no longer facing a restriction := SUM ( fact_state_ingredient[no_longer_facing] ) -- #,0
Net change in patients facing a restriction :=                                  -- #,0
[Patients newly facing a restriction] - [Patients no longer facing a restriction]
Newly facing, % of patients := DIVIDE ( [Patients newly facing a restriction], [Patients (2024)] )  -- 0.0%
```

Patient counts are beneficiary-drug pairs from the 2024 Part D prescriber file. Counts under 11 are suppressed at source and counted as 5.

### FRM deployment

```DAX
Selected headcount := SELECTEDVALUE ( fact_frm_scenarios[headcount], 100 )

Barrier patients, friction-aware :=                             -- #,0
CALCULATE ( SUM ( fact_frm_scenarios[barrier_patients_covered] ),
            fact_frm_scenarios[plan] = "friction-aware" )

Barrier patients, top-volume :=                                 -- #,0
CALCULATE ( SUM ( fact_frm_scenarios[barrier_patients_covered] ),
            fact_frm_scenarios[plan] = "top-volume baseline" )

Gain vs top-volume :=                                           -- +0%;-0%
DIVIDE ( [Barrier patients, friction-aware] - [Barrier patients, top-volume],
         [Barrier patients, top-volume] )

-- What-if uplift: create a numeric range parameter 'Uplift' (0.05 to 0.20, step 0.01)
Patients helped, friction-aware :=                              -- #,0
[Barrier patients, friction-aware] * SELECTEDVALUE ( Uplift[Uplift], 0.10 )

Extra patients helped vs top-volume :=                          -- #,0
( [Barrier patients, friction-aware] - [Barrier patients, top-volume] ) * SELECTEDVALUE ( Uplift[Uplift], 0.10 )
```

Use `fact_frm_scenarios[headcount]` as a single-select slicer.

### Patients (MEPS, class level)

```DAX
-- The table is long: pick the metric in the measure, and the population and period with slicers
-- (defaults: all ages, 2019-2024). Unreliable estimates (AHRQ rule) return blank.
MEPS estimate (reliable) :=
CALCULATE ( AVERAGE ( fact_meps_class_profile[estimate] ),
            fact_meps_class_profile[reliable] = TRUE () )

Persistence (MEPS) :=                                           -- 0%
CALCULATE ( [MEPS estimate (reliable)], fact_meps_class_profile[metric] = "persistence" )

OOP share (MEPS) :=                                             -- 0%
CALCULATE ( [MEPS estimate (reliable)], fact_meps_class_profile[metric] = "oop_share" )

Low adherence (MEPS) :=                                         -- 0%
CALCULATE ( [MEPS estimate (reliable)], fact_meps_class_profile[metric] = "low_adherence" )
```

A scatter of `[AFS (claims-weighted)]` (contract year 2024) against `[Persistence (MEPS)]`, by `dim_class[drug_class]`, is the class-level comparison from Phase 3b. It shows classes, not patients (an ecological comparison).

### Model monitoring

```DAX
Test AUROC :=                                                   -- 0.000
CALCULATE ( AVERAGE ( fact_model_metrics[auroc] ),
            fact_model_metrics[model] = "lightgbm", fact_model_metrics[split] = "test (panel 28+)" )

Subgroup TPR := AVERAGE ( fact_model_subgroups[tpr] )           -- 0%

TPR gap (pts) :=                                                -- 0
VAR g = FILTER ( fact_model_subgroups,
                 fact_model_subgroups[n] >= 100 && fact_model_subgroups[group] <> "unknown"
                 && fact_model_subgroups[dimension] <> "overall" )
RETURN ( MAXX ( g, fact_model_subgroups[tpr] ) - MINX ( g, fact_model_subgroups[tpr] ) ) * 100

Observed / expected := AVERAGE ( fact_model_subgroups[obs_exp] )   -- 0.00
Calibration flag :=
IF ( [Observed / expected] < 0.90 || [Observed / expected] > 1.10, "Recalibrate", "OK" )
```

## Report pages

| Page | Visuals | Slicers |
|---|---|---|
| **Overview** | KPI cards: patients newly facing a restriction, net change, FRM gain at 100, L1 test AUROC. Line: `fact_formulary_trend` PA / QL / tier ≥ 4 by quarter | none |
| **Access friction** | Bar: `[AFS (claims-weighted)]` by class (top 20). Table: ingredients with AFS, barrier 2024 → 2026. Scatter: class AFS vs MEPS persistence | contract year, `is_specialty`, `is_chronic`, class |
| **Early warning** | Filled map by `dim_state[state]`: `[Newly facing, % of patients]`. Bar: top ingredients by newly facing. Table by state | class, `is_specialty` |
| **FRM deployment** | Line: barrier patients by headcount, two plans. Cards: gain, extra patients helped. Bar: FRMs by state (100). Table: flagged prescribers by specialty | headcount, Uplift parameter |
| **Model monitoring** | Dot plot: TPR by group (`fact_model_subgroups`, label L1). Table: metrics by label. Card: calibration flag | label, dimension |

Formatting:
- **Colors:** use the categorical colors in order: #257de0 (friction-aware, 2024), #f47230 (top-volume, 2026), #00b894 and #f2a600. Use one hue for sequential map shading.
- **Map:** shows state-level `afs_county` or early-warning values. Remember that county variation is tiny (PRIORITIZATION.md), so state-level shading is the honest view.
- **Text:** captions name the data source and grain. For example: *Part D, 2024 prescriber volume, beneficiary-drug pairs*.

## Governance notes

- **No row-level security is needed.** Every table is an aggregate.
- **No NPI or clinician names.** Prescriber-level scores stay in the data directory. The report shows counts by specialty and state only.
- **MEPS cells:** MEPS cells under the AHRQ reliability rule are flagged `reliable = FALSE` and are hidden by the measures above. Don't build visuals on raw `estimate` without that filter.
- **Refresh:** rerun the phase commands, then `saa powerbi export`, then refresh the dataset. Nothing connects to a live source.
