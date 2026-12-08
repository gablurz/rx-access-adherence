# Governance

Phase 6 expands this for model governance in a patient-services setting. This version covers data use.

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
- **Phase 5:** the `saa.optimize` modules read only CMS tables; a unit test scans them for MEPS tables, person IDs and feature frames. Prescriber-level scores and the optimizer's prescriber selections stay in the data directory. Exports are counts by specialty or state (states with fewer than 11 covered prescribers are folded together), so no NPI or clinician name is committed.
- Trained models stay in `data/models/` (they were fit on MEPS persons) and are not committed.
- Notebook outputs are stripped before commit (the pre-commit hook is still to come).
- CMS prescriber data is public by NPI. Targeting outputs are still shown as a method demonstration, and the README doesn't single out named clinicians.

## Other sources' terms

- **CMS public files** (SPUF, Part D Prescribers, Spending by Drug, CPSC): public use, no PHI. CMS suppresses small counts at source (prescriber rows < 11 claims; CPSC enrollment ≤ 10 shown as `*`).
- **CDC/ATSDR SVI** and **HRSA** data: public.
- **NLM RxNorm/RxNav:** API use without a UMLS license. Phase 2 uses only no-license content.

## Model use (Phase 6 expands)

Models prioritize *who to offer help to first*. They are never used to deny or restrict access to support.
