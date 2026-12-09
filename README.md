# rx-access-adherence

[![ci](https://github.com/gablurz/rx-access-adherence/actions/workflows/ci.yml/badge.svg)](https://github.com/gablurz/rx-access-adherence/actions/workflows/ci.yml)

**How do adherence, persistence and market-access barriers differ across therapeutic classes, and what goes along with those differences: cost, formulary restrictions, patient characteristics, dosing and route?**

This is a portfolio project in patient-services analytics. A biotech patient services team usually works from hub, specialty-pharmacy (SP) and claims data (IQVIA, Komodo, Symphony) to predict:

- delayed treatment start
- non-adherence
- discontinuation
- access and reimbursement barriers

It then uses those predictions to target support such as copay assistance, prior-authorization help and field reimbursement outreach.

That patient-level data is not public. This project rebuilds the same analyses from **real, public, de-identified data only**. There are no synthetic patients and no PHI.

| Track | Data | Unit | Stands in for |
|---|---|---|---|
| **A: adherence and persistence** | AHRQ MEPS Household Component (2019–2024) | person × drug | Longitudinal claims / SP dispense data (IQVIA LAAD, Komodo) |
| **B: market access** | CMS Part D formulary files, Part D Prescribers, CDC SVI | plan × drug, prescriber × drug, county | Formulary data (MMIT/Fingertip), hub benefit-verification and PA outcomes, payer mix |

**Start here:** the plain-language [OVERVIEW](docs/OVERVIEW.md) (one page, seven findings with charts), then the [domain primer](docs/DOMAIN_PRIMER.md) if hub, PA or PDC are new terms.

## At a glance

- **Much apparent drop-off is a switch, not a lapse:** within-class switches are about half of non-persistence in antidiabetics and bronchodilators, so discontinuation outreach should exclude them.
- **Who stops is only partly predictable** (AUROC 0.66), and age is the one driver shared by every class. Enough to rank outreach, not to decide it.
- **Copay support pays off where patients actually pay a lot:** capping OOP at $10 per 30 days would keep about 40 more anticoagulant starters per 1,000 on therapy; in most generic classes it changes little.
- **Prior authorization is rising and is about the drug and plan, not the place:** 4.2 million Part D patient-drug pairs face new restrictions from 2024 to 2026 rules.
- **Friction-aware field targeting beats volume targeting:** at 100 FRMs it reaches 13% more specialty patients facing PA or step therapy than a top-volume plan.
- **One risk cut-off reaches groups unevenly:** a top-20% list catches 71% of non-persistent 18–44-year-olds and 14% of those 65+. Capacity per age band closes most of the gap.

Every number comes from public data under stated assumptions; each phase report gives the intervals, sensitivity runs and limits.

## How it works

```
 AHRQ MEPS (2019–24) ─┐                                     ┌─► person-level models, survival, SHAP (Phase 3)
                      ├─► raw ─► bronze ─► silver ─► gold ──┼─► class profiles, causal estimates (3b, 4)
 CMS Part D formulary,│   (Parquet)  (DuckDB SQL models,    ├─► access friction score, early warning, FRM MIP (5)
 prescribers, enroll- ┘             data-quality tests)     └─► drift, subgroup audit, MLflow (6)
 ment; CDC SVI; HRSA                                                     │
                                                                         ▼
                              small-cell gate (n ≥ 11, no IDs) ─► docs/*.md, powerbi/data/*.csv
                                                                         │
                                       Streamlit app · Power BI spec · Databricks bundle · Snowflake DDL
```

- One CLI (`saa`) runs every stage; `uv run saa all` runs them in order. Logic lives in `src/saa` and `sql/`; notebooks are for exploration only.
- MEPS and CMS meet only as drug-class aggregates. MEPS person-level tables never leave the data directory.
- Every exported table passes `governance.write_csv` (at least 11 unweighted records per row, no person or prescriber IDs). CI re-checks the committed CSVs.

## Quick start

```bash
uv sync --extra models --extra viz --extra causal --extra optimize   # Python 3.11+
uv run pytest
uv run saa all     # full pipeline; works in PowerShell, bash and CI
```

A `Makefile` wraps the same commands for anyone with GNU make. Each stage also runs on its own:

| Command | Does | Report |
|---|---|---|
| `uv run saa ingest all` | Downloads every public source and converts it to bronze Parquet | [DATA_SOURCES](docs/DATA_SOURCES.md) |
| `uv run saa transform all` | Builds drug reference tables, silver and gold SQL models, data-quality tests | [MAPPING_COVERAGE](docs/MAPPING_COVERAGE.md) |
| `uv run saa models run` | Trains and tests the person-level models | [MODEL_RESULTS](docs/MODEL_RESULTS.md) |
| `uv run saa classes run` | Builds the drug-class profiles | [CLASS_PROFILES](docs/CLASS_PROFILES.md) |
| `uv run saa causal run` | Estimates the effects of out-of-pocket cost and prior authorization (about 2 min) | [CAUSAL_RESULTS](docs/CAUSAL_RESULTS.md) |
| `uv run saa prioritize run` | Scores access friction and plans field reimbursement manager (FRM) coverage (about 3 min) | [PRIORITIZATION](docs/PRIORITIZATION.md) |
| `uv run saa monitor run` | Audits the models by subgroup, checks drift, logs to a local MLflow registry (about 1 min) | [MONITORING](docs/MONITORING.md), [MODEL_CARD](docs/MODEL_CARD.md) |
| `uv run saa powerbi export` | Writes the gated Power BI star schema to `powerbi/data` | [MODEL_SPEC](docs/MODEL_SPEC.md) |
| `uv run saa platforms snowflake` | Generates the Snowflake DDL and load script from the outputs | [PLATFORMS](docs/PLATFORMS.md) |

See also [DATA_DICTIONARY](docs/DATA_DICTIONARY.md) and [PLAN](docs/PLAN.md).

**Reproducing.** `uv run saa all` was run from a fresh clone with an empty data directory on 2026-12-08 (Windows 11, 12 threads, home broadband). It took 5 h 8 min: about 4 h of downloads (mostly 31 quarters of formulary files and six years of prescriber files), 1 h for the SQL pipeline and about 15 min for every analysis stage. The data directory ends at about 16 GB. CMS outputs and the MEPS class profiles matched the committed files exactly. Model results did not, because DuckDB join order fed the cross-validation folds. The frames are now sorted, LightGBM is deterministic and the FRM solver has room to finish, so two rebuilds give identical model, causal, FRM and monitoring outputs. The hierarchical cross-class model agrees to about 5 significant digits (PLAN §11). Two inputs move on their own: HRSA's HPSA file is a daily snapshot, and RxNav answers are cached on the first run, so a later first run can map a few NDCs differently.

**Data location:** by default data goes in `./data`. To keep tens of GB out of a synced folder (OneDrive, Dropbox), create a `.env` file in the repo root with `SAA_DATA_DIR=C:/path/outside/sync`. The file is gitignored.

## Results by phase

**Phase 1 ingest** (`uv run saa ingest all`) downloads:
- MEPS 2019–2024, about 125 MB
- Part D Prescribers 2019–2024, kept as Parquet only
- 31 quarters of Part D formulary files, read directly from CMS's zips
- monthly plan enrollment
- SVI and HPSA

`uv run saa ingest --help` lists the individual steps. Downloads resume, and finished steps are skipped on rerun.

**Phase 2 pipeline** (`uv run saa transform all`):
- builds drug reference tables: NDC → RxCUI → ingredient → Multum class and ATC4, from NLM's RxNav API (answers cached locally, so reruns are offline)
- runs the SQL models in `sql/silver` and `sql/gold` (DuckDB) and the data-quality tests in `sql/tests`
- writes [docs/MAPPING_COVERAGE.md](docs/MAPPING_COVERAGE.md)

The gold tables are `person_drug_episodes`, `person_drug_adherence` and `person_drug_years` (MEPS; never exported), plus `plan_drug_access`, `formulary_quarter`, `prescriber_drug_volume` and `county_access_context` (CMS and area data). See [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

**Phase 3 models** (`uv run saa models run`), on MEPS panels 24–27, tested on panel 28:

| Label | Population | Test AUROC (LightGBM) | Lift, top 10% |
|---|---|---|---|
| L1 non-persistence | 14.6k chronic new starts | 0.66 | 1.8× |
| L2 low adherence | 21.9k continuing users, 2-year window | 0.56 | 1.2× |
| L3 high OOP share (≥ 50%) | 225k chronic person-drug-years | 0.82 | 2.3× |

Survival models, SHAP drivers and a cross-class comparison (pooled, per-class and hierarchical models) are in [docs/MODEL_RESULTS.md](docs/MODEL_RESULTS.md). Headlines:
- **Persistence is hard to predict from survey data.** Who stops a new chronic drug depends mostly on the drug class, the fill length (90-day starts persist) and age. Discrimination is modest, but the top-risk decile still has nearly twice the base rate. That is enough to rank outreach, not to decide it.
- **Age is the one universal driver.** Younger patients are less persistent in all 21 classes.
- **Cost matters, but modestly and fairly evenly across classes.** Higher OOP per 30 days at start shortens time on therapy (Weibull time ratio 0.91 per SD). Classes don't differ significantly in cost sensitivity.
- **Branded products are a universal adherence risk** among continuing users, in 20 of 21 classes.
- **Cost burden is very predictable** from drug price, insurance and income. That suits copay-support targeting.

**Phase 3b drug-class profiles** (`uv run saa classes run`): 43 classes, each profiled from MEPS (survey-weighted, AHRQ reliability rule) and from Part D formularies (2019–2024, enrollment-weighted). The two sources meet only as class-level aggregates. Results are in [docs/CLASS_PROFILES.md](docs/CLASS_PROFILES.md). These are comparisons *across classes* (ecological), not statements about individual patients. Headlines:
- **Classes where some versions need prior authorization have lower persistence, but this depends on how PA is counted.** Among Medicare-covered users, classes that more Part D formularies put under PA on *any* listed version have lower persistence, even after allowing for OOP cost and brand use (partial Spearman −0.66, 19 classes). The result holds without enrollment weighting, without 2020 and without bronchodilators. Counting PA only when *every* version needs it, the link weakens to −0.34 (CI −0.71 to +0.21): Part D almost never restricts every version of these chronic classes (at most 3.3% of enrollees), so there is too little variation to test. Step therapy shows no link under either definition.
- **Cost raises drop-off within a class.** Each +1 SD in log OOP per 30 days raises the odds of non-persistence by 9% (OR 1.09, 1.04–1.15). Per extra $10, the loss is largest in cheap generic classes (anticonvulsants, ACE inhibitors, diuretics: about 3–4 points), but the class ranking is uncertain.
- **Much apparent drop-off is a switch.** Within-class switches are 49% of non-persistence in antidiabetics and 57% in bronchodilators. Discontinuation outreach should exclude them.
- **Two archetypes, not many.** Generic maintenance classes form one group. Branded, high-tier classes (anticoagulants, antidiabetics, antipsychotics, bronchodilators, CNS stimulants, sex hormones) form the other. The grouping is the same with or without counting switches as persistence.
- **Low adherence follows the person.** A person who under-fills one drug tends to under-fill the others (within-person correlation 0.42). That argues for person-level, not drug-level, adherence support, though a household reporting habit could produce the same pattern.

**Phase 4 causal estimates** (`uv run saa causal run`). Two analyses that never share data. Affordability uses double machine learning on MEPS new starts, with drug price, payer and fill length held fixed. Access uses a Part D panel of drug × state × year, 2019–2024, analysed with fixed effects and an event study. Results are in [docs/CAUSAL_RESULTS.md](docs/CAUSAL_RESULTS.md). These are estimates under stated assumptions, with sensitivity bounds. Headlines:
- **OOP cost has a small average effect on persistence once drug price is held fixed.** +$10 per 30 days costs +0.7 persistence points (CI −0.7 to +2.1). About 60% of the Phase 3 association came from price, payer and fill length, not from what the patient pays. Placebos are null.
- **Copay support pays off where patients actually pay a lot.** Capping OOP at $10 per 30 days would keep about 40 more anticoagulant starters per 1,000 on therapy (CI 9–72), because 64% of them pay more than $10. In most generic classes few patients pay that much, so a cap changes little.
- **Classes don't differ detectably in cost sensitivity.** Neither the class-equality test nor the causal-forest calibration finds heterogeneity beyond noise.
- **Prior authorization goes with modestly fewer claims.** +10 points of enrollees facing PA means −1.6% claims (CI −3.9% to +0.7%). Excluding GLP-1 agonists, it is −2.2% (−3.8% to −0.6%), mostly through fewer prescribers. Counting PA only when every version needs it gives −2.3% (−5.0% to +0.6%).
- **Plans add PA to drugs whose use is already rising.** Claims run 7–9% above controls two years before PA is added; the 2024 GLP-1 wave is the clearest case. That biases naive estimates toward zero.

**Phase 5 prioritization** (`uv run saa prioritize run`). CMS data only. An Access Friction Score (AFS) per formulary × drug × year combines PA, step therapy, quantity limits, tier, cost share and pharmacy network, with PCA weights and an equal-weight version alongside. Contract-year 2026 formularies applied to 2024 prescribing give an early warning, and a mixed-integer program (PuLP + HiGHS) places FRMs. Results are in [docs/PRIORITIZATION.md](docs/PRIORITIZATION.md). Headlines:
- **Friction is about the drug and the plan, not the place.** County-level specialty AFS barely varies (SD 0.04 vs about 1 across drugs) and is almost unrelated to SVI (Spearman +0.11).
- **Restrictions are rising for 4.2 million patient-drug pairs from 2024 to 2026.** The increases concentrate in Beers-list drugs for older adults (alprazolam 1% → 33% of enrollees facing PA), the GLP-1 agonists (to 100%) and the RSV vaccine. 1.8 million pairs lose a restriction.
- **Friction-aware FRM targeting beats top-volume targeting under the same headcount.** At 100 FRMs it reaches 13% more specialty patients facing PA or step therapy (808k vs 716k), +32% at 25 FRMs and +22% at 50. The gain disappears at 200 FRMs, when both plans cover nearly every high-friction prescriber. Capacity and uplift are stated assumptions.
- **Phase 5 counts PA only when every version of a drug is restricted.** The "any version" flag, primary in Phases 3b and 4, makes generics such as duloxetine look restricted when only a niche product is. Both phases now report the every-version result as well (above).

**Phase 6 monitoring and governance** (`uv run saa monitor run`). A subgroup audit of each model on the test panel, PSI drift across MEPS panels and SPUF quarters, and MLflow tracking (local SQLite store and registry, kept in the data directory). Results are in [docs/MONITORING.md](docs/MONITORING.md); the [model card](docs/MODEL_CARD.md) and [governance rules](docs/GOVERNANCE.md) are complete. Headlines:
- **The L1 model ranks equally well across groups** (AUROC 0.61–0.71, all intervals overlapping), **but one risk cut-off reaches groups very unevenly.** A top-20% outreach list catches 71% of non-persistent 18–44-year-olds and 14% of those 65+. Setting capacity by age band cuts that gap from 56 to 6 points and catches 30% instead of 32% of events.
- **Inputs don't drift; outcomes do.** No feature has a PSI above 0.05 between training and test panels, yet L1 under-predicts non-persistence in the test panel by 13%. Input monitoring alone would miss this; L1 needs recalibration before any use.
- **Formulary restrictions creep up every contract year:** PA on every version from 22.8% to 28.1% of enrollee-drug pairs (2019Q4 to 2026Q3), quantity limits from 28.6% to 39.2%. Estimated OOP has shifted enough since 2024 (PSI 0.12) that the Phase 5 friction score is due for re-basing.

**Phase 7 Power BI, app and overview.**
- **[docs/OVERVIEW.md](docs/OVERVIEW.md):** a one-page, plain-language summary for a patient-services director. It covers the question, the data and its limits, seven findings each with one chart, what a hub or field team would do differently, and what real program data would change.
- **Power BI:** `powerbi/data` holds 16 gated CSVs (dimensions for drug, class and state; facts for friction, early warning, FRM scenarios, MEPS class profiles and model monitoring). [docs/MODEL_SPEC.md](docs/MODEL_SPEC.md) gives the relationships, DAX measures and report pages. MEPS and CMS tables meet only at drug class.
- **Streamlit app:** five pages (Overview, mirroring OVERVIEW.md; Access friction; Early warning, with a state map; FRM deployment, with headcount and uplift controls; Models & fairness). It reads only the committed CSVs, so it runs from a clean clone without downloading any data:

```
uv sync --extra models --extra viz
uv run streamlit run app/streamlit_app.py
```

**Phase 8 Databricks and Snowflake** ([docs/PLATFORMS.md](docs/PLATFORMS.md)). Validated offline, not deployed to a live workspace or account.
- **Databricks Asset Bundle** (`databricks/`): one job whose tasks call the same `saa` CLI stages as `uv run saa all`, on a single-node cluster, then publishes CMS gold tables and the gated marts to Unity Catalog as Delta. MEPS person-level files stay on the cluster's local disk and are never published.
- **Snowflake** (`snowflake/`): setup, DDL generated from the real output schemas, `PUT`/`COPY` load, views that port the weighted DAX measures, grants and tags. Analysts and BI see only the gated mart.
- **Tests** check the job order against the CLI, that no person-level table can be published, that every gold model transpiles to Snowflake and Databricks SQL (sqlglot), and that the Snowflake views give the same numbers as the marts when run in DuckDB. The key check found two drug classes missing from `dim_class`; fixed.

Scope: pharmacy-benefit (self-administered) drugs only. Physician-administered Part B drugs are out of scope for now.

## Repository layout

| Path | Contents |
|---|---|
| `src/saa/` | the package: `ingest`, `reference`, `transform`, `features`, `models`, `classes`, `causal`, `optimize`, `monitoring`, `powerbi`, `app`, `platforms`, `governance.py`, `cli.py` |
| `sql/` | DuckDB models: `silver/`, `gold/` (one SELECT per file, run in prefix order) and `tests/` |
| `tests/` | pytest suite; runs without downloaded data (fixtures and committed CSVs) |
| `docs/` | plan, reports per phase, model card, governance, primer; `figures/` holds gated CSVs and charts |
| `powerbi/data/` | gated star-schema CSVs for Power BI ([MODEL_SPEC](docs/MODEL_SPEC.md)) |
| `app/` | Streamlit entry point |
| `databricks/`, `snowflake/` | Phase 8 deployment ([PLATFORMS](docs/PLATFORMS.md)) |
| `notebooks/` | exploration only |
| `.github/workflows/ci.yml` | ruff, mypy, pytest and the export gate on Ubuntu and Windows |

## Data use

MEPS public-use files are covered by AHRQ's data use terms. This repo never tries to re-identify anyone and never links MEPS to any other data at the person level. Raw and intermediate data stay in `data/`, which is gitignored and filled by download scripts. Only aggregated, small-cell-checked outputs are committed. See [docs/GOVERNANCE.md](docs/GOVERNANCE.md).

## Docs

- [PLAN](docs/PLAN.md): datasets, linkage, taxonomy, labels, models, risks
- [DOMAIN_PRIMER](docs/DOMAIN_PRIMER.md): hub, SP, BV, PA, step therapy, PDC, persistence, copay accumulators, FRM
- [DATA_SOURCES](docs/DATA_SOURCES.md) · [DATA_DICTIONARY](docs/DATA_DICTIONARY.md) · [MAPPING_COVERAGE](docs/MAPPING_COVERAGE.md) · [MODEL_RESULTS](docs/MODEL_RESULTS.md) · [CLASS_PROFILES](docs/CLASS_PROFILES.md) · [CAUSAL_RESULTS](docs/CAUSAL_RESULTS.md) · [OVERVIEW](docs/OVERVIEW.md) · [PRIORITIZATION](docs/PRIORITIZATION.md) · [MONITORING](docs/MONITORING.md) · [MODEL_CARD](docs/MODEL_CARD.md) · [MODEL_SPEC](docs/MODEL_SPEC.md) · [PLATFORMS](docs/PLATFORMS.md) · [GOVERNANCE](docs/GOVERNANCE.md)
