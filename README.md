# rx-access-adherence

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

> **Status: Phase 2 (pipeline) complete.** Bronze → silver → gold runs with `uv run saa transform all` (about 2 minutes after the one-time drug lookups). Drug mapping covers 99.8% of identifiable MEPS purchases and 99.7% of Part D claims; see [docs/MAPPING_COVERAGE.md](docs/MAPPING_COVERAGE.md), [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) and [docs/PLAN.md](docs/PLAN.md).

## Quick start

```bash
uv sync            # Python 3.11+
uv run pytest
uv run saa all     # full pipeline; works in PowerShell, bash and CI
```

A `Makefile` wraps the same commands for anyone with GNU make.

**Data location:** by default data goes in `./data`. To keep tens of GB out of a synced folder (OneDrive, Dropbox), create a `.env` file in the repo root with `SAA_DATA_DIR=C:/path/outside/sync`. The file is gitignored.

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

The gold tables are `person_drug_episodes` and `person_drug_years` (MEPS; never exported), plus `plan_drug_access`, `formulary_quarter`, `prescriber_drug_volume` and `county_access_context` (CMS and area data). See [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

Scope: pharmacy-benefit (self-administered) drugs only. Physician-administered Part B drugs are out of scope for now.

## Data use

MEPS public-use files are covered by AHRQ's data use terms. This repo never tries to re-identify anyone and never links MEPS to any other data at the person level. Raw and intermediate data stay in `data/`, which is gitignored and filled by download scripts. Only aggregated, small-cell-checked outputs are committed. See [docs/GOVERNANCE.md](docs/GOVERNANCE.md).

## Docs

- [PLAN](docs/PLAN.md): datasets, linkage, taxonomy, labels, models, risks
- [DOMAIN_PRIMER](docs/DOMAIN_PRIMER.md): hub, SP, BV, PA, step therapy, PDC, persistence, copay accumulators, FRM
- [DATA_SOURCES](docs/DATA_SOURCES.md) · [DATA_DICTIONARY](docs/DATA_DICTIONARY.md) · [MAPPING_COVERAGE](docs/MAPPING_COVERAGE.md) · [MODEL_CARD](docs/MODEL_CARD.md) · [GOVERNANCE](docs/GOVERNANCE.md)
