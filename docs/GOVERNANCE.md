# Governance

Data use (MEPS DUA and repo data rules) and model governance for a patient-services setting. The model card is [MODEL_CARD.md](MODEL_CARD.md); monitoring results are in [MONITORING.md](MONITORING.md).

## MEPS data use agreement (verbatim)

Quoted from the documentation of MEPS HC-254A (2024 Prescribed Medicines), section A, retrieved 2026-12-02. Every MEPS public-use file carries the same text.

> Individual identifiers have been removed from the micro-data contained in these files. Nevertheless, under Sections 308 (d) and 903 (c) of the Public Health Service Act (42 U.S.C. 242m and 42 U.S.C. 299a-1), data collected by the Agency for Healthcare Research and Quality (AHRQ) and/or the National Center for Health Statistics (NCHS) may not be used for any purpose other than the purpose for which they were supplied; any effort to determine the identity of any reported cases is prohibited by law.
>
> Therefore, in accordance with the previously referenced federal statute, it is understood that:
>
> 1. No one is to use the data in this dataset in any way except for statistical reporting and analysis.
> 2. If the identity of any person or establishment should be discovered inadvertently, then (a) no use will be made of this knowledge, (b) Director - Office of Management Services AHRQ will be advised of this incident, (c) the information that would identify any individual or establishment will be safeguarded or destroyed, as requested by AHRQ, and (d) no one else will be informed of the discovered identity.
> 3. No one will attempt to link this dataset with individually identifiable records from any datasets other than the Medical Expenditure Panel Survey or the National Health Interview Survey. Furthermore, linkage of the Medical Expenditure Panel Survey and the National Health Interview Survey may not occur outside the AHRQ Data Center, NCHS Research Data Center (RDC) or the U.S. Census RDC network.
>
> By using these data you signify your agreement to comply with the previously stated statutorily based requirements with the knowledge that deliberately making a false statement in any matter within the jurisdiction of any department or agency of the federal government violates Title 18, Part 1, Chapter 47, Section 1001 (18 U.S.C. 1001), and is punishable by a fine of up to $10,000 or up to 5 years in prison.
>
> AHRQ requests that users cite AHRQ and the Medical Expenditure Panel Survey as the data source in any publications or research based on these data.

**Citation used in this repo:** Agency for Healthcare Research and Quality. *Medical Expenditure Panel Survey, Household Component*, public-use files 2019–2024. Rockville, MD: AHRQ.

## How this repo complies

| DUA requirement | Control in this repo |
|---|---|
| Statistical reporting and analysis only | The project's purpose; no person-level output anywhere |
| No attempt to identify anyone | No re-identification work; outputs are aggregates only; small-cell rule (below) |
| No linkage to identifiable records from other datasets | MEPS joins only to other MEPS files (by `DUPERSID`) and to drug-level reference tables (NDC → RxNorm), which hold no person data. MEPS meets CMS data **only as class-level aggregates** (PLAN.md §3). County data (SVI, HPSA) never touches MEPS. |
| Inadvertent discovery | Stop, don't record it, notify AHRQ as above |
| Cite AHRQ/MEPS | Citation above, plus README |

## Repo data rules

- `data/` (or the `SAA_DATA_DIR` set in `.env`) is gitignored. Raw data is only downloaded by `saa ingest`.
- Only **aggregated** tables leave the data directory. Each exported cell needs **≥ 11 unweighted MEPS persons**, and published survey-weighted estimates follow AHRQ reliability rules (unweighted n ≥ 100, relative standard error ≤ 30%).
- Generated docs (`meps_variable_check.md`, `DATA_SOURCES.md`) hold file-level metadata only: variable names, row counts, reserved-code rates.
- **Export gate (Phase 3):** every table written outside the data directory goes through `saa.governance.write_csv`. That function refuses files without an `n_unweighted` column, any row under 11, and any person-identifier column. `uv run saa models check-exports` and the pytest `test_committed_exports_pass_gate` re-check every CSV in `docs/figures/` and `powerbi/data/`. Charts are drawn only from these gated tables; no per-person points such as SHAP beeswarms are plotted.
- **Class-level linkage (Phase 3b):** MEPS class estimates (`saa.classes.meps_profile`) and Part D class aggregates (`saa.classes.cms_profile`) are computed in separate modules. A unit test scans both: the CMS module may not reference MEPS tables or person IDs, and the MEPS module may not reference CMS tables. The two meet only as one row per drug class. Published MEPS cells follow the AHRQ reliability rule; less reliable cells (n ≥ 100, RSE > 30%) are used only as inputs to class-level correlations and are blank in published tables.
- **Phase 4:** the affordability model (`saa.causal.affordability`) reads only MEPS frames, and the PA panel (`saa.causal.access_panel`) only CMS tables. A unit test scans both modules for cross-references. Phase 4 exports are effect estimates, not person- or prescriber-level rows. Event lists name drugs, never prescribers.
- **Phase 7:** `powerbi/data` and the Streamlit app hold only gated aggregates; pytest re-checks every CSV there. MEPS and CMS tables are separate files that share only the drug-class key. The app reads nothing from the data directory.
- **Phase 5:** the `saa.optimize` modules read only CMS tables; a unit test scans them for MEPS tables, person IDs and feature frames. Prescriber-level scores and the optimizer's prescriber selections stay in the data directory. Exports are counts by specialty or state (states with fewer than 11 covered prescribers are folded together), so no NPI or clinician name is committed.
- Trained models stay in `data/models/` (they were fit on MEPS persons) and are not committed.
- Notebook outputs are stripped before commit (the pre-commit hook is still to come).
- CMS prescriber data is public by NPI. Targeting outputs are still shown as a method demonstration, and the README doesn't single out named clinicians.

## Other sources' terms

- **CMS public files** (SPUF, Part D Prescribers, Spending by Drug, CPSC): public use, no PHI. CMS suppresses small counts at source (prescriber rows < 11 claims; CPSC enrollment ≤ 10 shown as `*`).
- **CDC/ATSDR SVI** and **HRSA** data: public.
- **NLM RxNorm/RxNav:** API use without a UMLS license. Phase 2 uses only no-license content.

## Shared platforms (Phase 8)

The Databricks and Snowflake deployments (docs/PLATFORMS.md) follow the same rules:

- MEPS person-level tables are never written to shared storage. On Databricks they exist only on the job cluster's local disk during a run; `publish_delta.py` refuses any person-level table name. Snowflake never receives them.
- Shared platforms get the gated aggregates already committed in `powerbi/data`, plus CMS gold tables. CMS prescriber rows (public by NPI) sit in a separate schema for engineers, not in the analyst-facing mart.
- Models fit on MEPS persons are not registered in a shared workspace registry (the job runs `monitor run --no-mlflow`).
- Production runs use a service principal, not a person's credentials.

## Model governance

How a patient-services team would run these models. The repo implements the checks; the roles are what a real program would add.

### Use rules

- **Prioritize, never deny.** Scores order outreach (calls, adherence support, benefits checks). They are never used to refuse, delay or reduce copay assistance, free drug, hub services or any benefit. A low score means "not first in the queue".
- **Human in the loop.** A case manager or FRM decides what to do with each flagged patient or prescriber; nothing is automated end to end.
- **No protected attributes as inputs.** Race/ethnicity is excluded and audited (MODEL_CARD.md). Adding any input that proxies for it needs a fairness review first.
- **Capacity by group where reach is uneven.** If one global cut-off leaves a group's TPR more than 20 points below the best-served group (currently age 65+ for L1), set capacity or quotas by that group and record the choice.
- **Explainable contact.** Staff can say why a patient was contacted, using drivers from MODEL_RESULTS.md, not a raw score. Patients can opt out.
- **Prescriber targeting is a method demonstration.** Prescriber scores (Phase 5) stay in the data directory; exports are counts by specialty or state, and no clinician is named.

### Lifecycle

| Stage | Control in this repo | What a real program adds |
|---|---|---|
| Build | Grouped CV, temporal holdout, sensitivity runs (`saa models run`) | Training on the program's own hub / SP data |
| Validate | Test-panel metrics, calibration, subgroup audit (`saa monitor run`) | Independent review by someone who didn't build the model |
| Register | Local MLflow registry (`saa-L1/L2/L3-lightgbm`) with parameters, metrics, audit tables and tags for intended use | Shared registry with approval stages and sign-off |
| Monitor | PSI on inputs and score, observed / expected by panel and by group, formulary drift (MONITORING.md triggers) | Monthly outcome feeds, alerting, dashboards |
| Change | Any retrain reruns the audit; the model card is updated with the new numbers | Change-control ticket and approval |
| Retire | Retire if AUROC falls below the training CV interval and recalibration doesn't fix it | Documented decommissioning |

### Current status (2026-12-08)

Several monitoring triggers fire (full list in MONITORING.md):

- L1 calibration: observed / expected 1.13 overall and about 1.27 for Hispanic patients and the 'other' group.
- Reach gaps of more than 20 points by age for all three models: TPR 16% for 65+ vs 71% for 18–44 on L1.
- The Access Friction Score re-base: estimated-OOP PSI 0.12 vs 2024.

None of the models would go live before L1 is recalibrated (overall, then checked by group) and capacity is set by age.

### Data handling for models

- Trained models, the MLflow store (SQLite and artifacts) and prescriber-level scores stay in the data directory. They were fit on MEPS persons or are keyed by NPI, so they are never committed or pushed to a shared server.
- The Phase 6 modules keep the DUA split: `saa.monitoring.fairness` and `saa.monitoring.drift` read only MEPS frames; `saa.monitoring.formulary_drift` reads only CMS tables. A unit test checks this.
- Subgroup metrics are exported only for groups with ≥ 11 rows, and AUROC only for groups with ≥ 100 rows and ≥ 20 events and non-events.
