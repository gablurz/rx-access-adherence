# PLAN: rx-access-adherence

Status: **Phase 0 approved 2026-12-02 with the decisions in section 10. Phases 1–9 complete.** Last updated 2026-12-08.

All file numbers and URLs in section 2 were checked against AHRQ, the data.cms.gov catalog (`data.json`), NLM and HRSA on 2026-12-02. Phase 1 (2026-12-02) confirmed every file and variable against the downloaded data; see [meps_variable_check.md](meps_variable_check.md) and [DATA_SOURCES.md](DATA_SOURCES.md). Section 11 lists what Phases 1–3 changed.

---

## 1. Question and framing

**Core question:** how do adherence, persistence and access barriers differ across therapeutic classes, and what correlates with those differences (cost, formulary restriction, patient characteristics, dosing, route)?

| Patient-services question | Industry data a biotech would use | Public stand-in here | What is lost |
|---|---|---|---|
| Who will discontinue or become non-adherent? | Longitudinal Rx claims (IQVIA LAAD, Komodo, Symphony), SP dispense feeds | MEPS Prescribed Medicines, linked across a panel's 2 years | Exact fill dates, size (MEPS has about 30k persons a year, not millions), specialty depth |
| Who struggles with cost? | Copay program and claims OOP, accumulator flags | MEPS out-of-pocket (self/family) payments per purchase | Accumulator/maximizer status, copay card use |
| Where is access hard? | Formulary data (MMIT, Fingertip), hub BV/PA outcomes | CMS Part D formulary files (tier, PA, step therapy, QL) | Commercial and Medicaid formularies, actual PA denials and turnaround time |
| Which prescribers and regions to support? | Rx claims by NPI, CRM call data | CMS Part D Prescribers by Provider and Drug | Non-Medicare volume, new-to-brand flags |
| Which intervention works? | Program data, sometimes randomized pilots | Observational causal estimates (DML / causal forests) | Randomization; estimates are associational with adjustment |

> **Domain note:** *Adherence* is how well a patient takes a drug while on it (typically PDC ≥ 0.8). *Persistence* is how long they stay on it before stopping. Patient services teams track both because they call for different interventions: reminders and education for adherence, versus affordability or side-effect management to prevent discontinuation.

---

## 2. Datasets (exact files, years, URLs)

### Track A: AHRQ MEPS Household Component (person-level, public-use)

**Years: 2019–2024**, six data years covering **Panels 24–28** across their full two-year windows (2024 data released Aug 2026).

**COVID handling (decision D1):** every headline result is reported twice, side by side:
- **All years:** panels 24–28, data years 2019–2024, with year fixed effects.
- **Excluding 2020:** drops data year 2020. For panel-based persistence this removes Panels 24 (2019–20) and 25 (2020–21), leaving Panels 26–28. For calendar-year metrics (adherence, OOP) only the 2020 year is dropped.

Differences between the two get called out rather than averaged away.

| Data year | Full-Year Consolidated | Prescribed Medicines | Medical Conditions |
|---|---|---|---|
| 2019 | HC-216 | HC-213A | HC-214 |
| 2020 | HC-224 | HC-220A | HC-222 |
| 2021 | HC-233 | HC-229A | HC-231 |
| 2022 | HC-243 | HC-239A | HC-241 |
| 2023 | HC-251 | HC-248A | HC-249 |
| 2024 | HC-256 | HC-254A | HC-255 |

| Panel | Years | Longitudinal file (2-year) |
|---|---|---|
| 24 | 2019–2020 | HC-225 |
| 25 | 2020–2021 | HC-234 |
| 26 | 2021–2022 | HC-244 |
| 27 | 2022–2023 | HC-252 |
| 28 | 2023–2024 | HC-257 |

We use the standard 2-year files only. COVID-era extensions (Panel 23: HC-226/HC-236; Panel 24: HC-235/HC-245) add rounds 6–9, which would make follow-up uneven across panels. They are excluded.

Additional MEPS files (confirmed in Phase 1):
- **Pooled linkage variance file, HC-036 (1996–2024 edition, `h36u24`).** Gives consistent strata/PSUs (`STRA9624`, `PSU9624`) when pooling years.
- **Condition-event link (CLNK) appendix files:** HC-213IF1, HC-220IF1, HC-229IF1 (2019–21), HC-239I, HC-248I, HC-254I (2022–24). They link a purchase (`LINKIDX` = `EVNTIDX`) to the ICD-10/CCSR condition it treats, to describe indications by class.
- The **longitudinal files carry each round's start and end month/year** (`BEGRFM1`…`ENDRFY5`) plus the 2-year weight `LONGWT`. Persistence timing can therefore use real calendar months per round, not just round numbers.

**Download pattern (verified):** `https://meps.ahrq.gov/mepsweb/data_files/pufs/h{num}/h{num}dta.zip` (Stata). For example, `h254a/h254adta.zip` returns 200 with 6.6 MB. ASCII/SAS/XLSX variants exist; we use Stata via `pyreadstat`. Codebooks are at `.../data_stats/download_data/pufs/h{num}/h{num}cb.pdf`.

**Key Prescribed Medicines variables (confirmed in the 2023 HC-248A codebook):**
- IDs and design: `DUPERSID`, `PANEL`, `RXRECIDX`, `PURCHRD` (round of purchase), `PERWTyyF`, `VARSTR`, `VARPSU`
- Drug: `RXNDC`, `RXDRGNAM`, `RXNAME`, `RXFORM`, `RXSTRENG`, `RXSTRUNT`, `RXQUANTY`, `RXFRMUNT`, `RXDAYSUP`
- Multum class: `TC1`, `TC1S1`, `TC1S1_1` (+ `TC2*`, `TC3*` for multi-class drugs)
- Start of therapy: `RXBEGMM` / `RXBEGYRX` ("month/year person started taking medicine")
- Payments: `RXSFyyX` (self/family = OOP), `RXPVyyX`, `RXMRyyX`, `RXMDyyX`, … , `RXXPyyX` (total)
- Pharmacy: `PHARTP1`–`PHARTP6` (pharmacy type, e.g. mail order)

All of these exist in every year 2019–2024 (Phase 1 check). Note the HC-248A erratum (Aug 2025), which corrected `RXDRGNAM`/`TC` values for a few NDCs. We apply it.

> **Domain note:** MEPS interviews each household in 5 rounds over about 2 years. Each "panel" is a new cohort. Prescription purchases are reported by round, not by date, so time resolution is about 5 months. That is the main difference from claims data, which carry the exact fill date.

### Track B: CMS and area context (plan-, prescriber-, county-level)

All CMS files come from the data.cms.gov catalog `https://data.cms.gov/data.json`. The downloader resolves the latest URL per period from the catalog rather than hard-coding file hashes.

| Dataset | Periods available | Unit | Landing page |
|---|---|---|---|
| **Quarterly Prescription Drug Plan Formulary, Pharmacy Network, and Pricing Information (SPUF)** | 2019 Q1 → 2026 Q3 (31 releases) | plan × drug (+ cost, pharmacy, pricing) | data.cms.gov/…/quarterly-prescription-drug-plan-formulary-pharmacy-network-and-pricing-information |
| Monthly Prescription Drug Plan Formulary and Pharmacy Network Information (PUF) | 2019-01 → 2026-11 (incl. CY2027 plans) | plan × drug | data.cms.gov/…/monthly-prescription-drug-plan-formulary-and-pharmacy-network-information |
| **Medicare Part D Prescribers by Provider and Drug** | DY2013 → **DY2024** | NPI × drug | data.cms.gov/…/medicare-part-d-prescribers-by-provider-and-drug |
| Medicare Part D Prescribers by Geography and Drug | DY2013 → DY2024 | state × drug | data.cms.gov/…/medicare-part-d-prescribers-by-geography-and-drug |
| Medicare Part D Prescribers by Provider | DY2013 → DY2024 | NPI (specialty, beneficiary mix, location) | data.cms.gov/…/medicare-part-d-prescribers-by-provider |
| Medicare Part D Spending by Drug | DY2024 | drug (brand/generic, spend, per-unit cost) | data.cms.gov/…/medicare-part-d-spending-by-drug |
| **CDC/ATSDR Social Vulnerability Index** | 2022 (latest) | county | atsdr.cdc.gov/place-health/php/svi/svi-data-documentation-download.html |
| HRSA HPSA, primary care | current (daily refresh) | shortage area → county | data.hrsa.gov/data/download (`BCD_HPSA_FCT_DET_PC.csv`) |
| **Monthly Enrollment by Contract/Plan/State/County (CPSC)** | monthly files (e.g. `monthly-enrollment-cpsc-2023-08`) | contract × plan × county | cms.gov/data-research/statistics-trends-and-reports/medicare-advantagepart-d-contract-and-enrollment-data/monthly-enrollment-contract/plan/state/county |
| *Optional:* Medicaid State Drug Utilization Data | yearly CSVs `download.medicaid.gov/data/StateDrugUtilizationData-{YYYY}.csv` | state × NDC × quarter | data.medicaid.gov |

**Formulary snapshot policy (decision D5):** ingest **every quarterly SPUF release**, 2019 Q1 → 2026 Q3 (31 quarters). This allows quarter-over-quarter friction trends and drift (PSI). To keep the footprint manageable, bronze keeps only the columns we use, as partitioned Parquet (`year=/quarter=`), and raw zips can be deleted after conversion (`saa ingest --prune-raw`).

**Enrollment weighting (decision D6):** class-level formulary metrics are computed **two ways**:
- **Enrollment-weighted (primary):** each plan is weighted by its enrollment from the CPSC file for the matching month. This answers "what share of *beneficiaries* face PA for this class". It is the right match for MEPS persistence, which is a patient outcome.
- **Unweighted (secondary):** each formulary counts once. This answers "what share of *plan designs* restrict this class", which is the market-access team's negotiating view.

CPSC suppresses county cells with ≤ 10 enrollees, so plan-level weights sum enrollment across counties and ignore suppressed cells. Lost enrollment is reported.

SPUF component files (confirmed from the CMS sample files): plan information, basic drugs formulary (`FORMULARY_ID`, `RXCUI`, `NDC`, `TIER_LEVEL_VALUE`, `PRIOR_AUTHORIZATION_YN`, `STEP_THERAPY_YN`, `QUANTITY_LIMIT_YN`), beneficiary cost (copay/coinsurance by tier and phase), excluded drugs, insulin, pharmacy networks, pricing, geographic locator (county → PDP/MA region).

### Drug reference data (no license required)

| Source | Use |
|---|---|
| **RxNav REST API** (`rxnav.nlm.nih.gov/REST`): `ndcstatus` (historical NDC → RxCUI), `rxcui/{id}/related` (→ ingredient, dose form, SBD/SCD) | NDC → RxCUI → ingredient; brand vs generic; dose form / route |
| **RxClass API**: class types incl. ATC1–4, EPC, MOA, VA, DISPOS | ATC mapping for portability; EPC as a second opinion on class |
| RxNorm *Current Prescribable Content* release (`RxNorm_full_prescribe_MMDDYYYY.zip`, no license) | Offline cache of RxNorm relationships |
| openFDA NDC directory (bulk JSON) | Route, marketing category, labeler; fallback for NDCs RxNav doesn't know |

The full RxNorm release needs a UMLS license, so we avoid it. API responses are cached to `data/raw/rxnav/` so reruns are offline and deterministic. USP categories aren't offered by RxClass, so ATC is the portable taxonomy.

---

## 3. Linkage: what joins, and what must never join

```mermaid
flowchart LR
  subgraph A["Track A: MEPS (person-level, stays in data/)"]
    PM[Prescribed Medicines<br/>per purchase] -- DUPERSID --> FYC[Full-Year Consolidated<br/>per person-year]
    PM -- DUPERSID+year --> PM2[Next-year PMED<br/>same panel]
    FYC -- DUPERSID --> LONG[Longitudinal panel file<br/>2-yr weights]
    PM -- CLNK --> COND[Medical Conditions]
  end
  subgraph REF["Drug reference (no persons)"]
    NDC[NDC → RxCUI → ingredient → ATC / Multum class]
  end
  subgraph B["Track B: CMS / area (no persons)"]
    F[Formulary plan×drug] --> PDA[plan_drug_access]
    P[Prescriber NPI×drug] --> PDV[prescriber_drug_volume]
    G[Geo locator / SVI / HPSA] --> CAC[county_access_context]
  end
  PM -. RXNDC .-> NDC
  F -. RXCUI .-> NDC
  P -. generic name .-> NDC
  A == "class-level aggregates only<br/>(ecological join)" ==> CP[(class_profile)]
  B == "class-level aggregates only" ==> CP
```

**Allowed joins**
- Within MEPS, by `DUPERSID` across files and years, as AHRQ intends: PMED ↔ FYC ↔ Conditions ↔ Longitudinal; PMED year *t* ↔ PMED year *t+1* for the same panel.
- MEPS drug codes (`RXNDC`) → public drug reference tables (RxNorm/ATC). This is a drug-level lookup; no person information leaves MEPS.
- CMS files with each other, by `FORMULARY_ID`/contract-plan, `RXCUI`, NPI, county FIPS.
- **MEPS ↔ CMS only at class level (or class × payer / class × region aggregates)**, after both sides are aggregated.

**Forbidden joins (enforced in code review and by a test that scans SQL/py for them)**
- No MEPS person/record joined to any external person-, provider-, plan- or county-level file.
- No attempt to place MEPS persons geographically below the public `REGION` (4 Census regions). That means SVI/HPSA (county) **never** attach to MEPS persons.
- No combining of rare attributes (rare drug × small class × demographics) to single out people. Outputs follow the small-cell rule (section 8).

---

## 4. Drug-class taxonomy

**Primary taxonomy: Multum Lexicon therapeutic classes from MEPS** (`TC1` level 1, about 20 categories; `TC1S1` level 2; `TC1S1_1` level 3). They are already on every MEPS record and are clinically meaningful (e.g. *cardiovascular → antihyperlipidemic → HMG-CoA reductase inhibitors*).

**Class bridge for CMS:** build a drug-level crosswalk `ingredient_rxcui → multum_class (L1/L2/L3) → ATC4`:
1. MEPS `RXNDC` → RxCUI (RxNav `ndcstatus`, handles historical NDCs) → ingredient (IN/MIN).
2. For each ingredient, take the modal Multum class across all MEPS records. This is a drug dictionary, not person data.
3. CMS formulary `RXCUI` → ingredient → the same crosswalk. CMS prescriber `Gnrc_Name` → ingredient via RxNav string match, with a reviewed override CSV for misses.
4. Add ATC4 via RxClass so the taxonomy carries over to IQVIA/Komodo-style data, which usually use ATC or USC.

Coverage targets, reported in Phase 2: ≥ 95% of MEPS purchases and ≥ 95% of Part D claims (by `Tot_Clms`) mapped to an ingredient and class.

**Drug-level attributes**

| Attribute | Source | Definition |
|---|---|---|
| Brand vs generic | RxNorm TTY (SBD/BPCK = brand; SCD/GPCK = generic); cross-check with Part D Spending by Drug | Per NDC/RxCUI |
| Route / dose-form group | RxNorm dose form → {oral solid, oral liquid, injectable, inhaled, topical, ophthalmic, other} | Per RxCUI |
| Dosing-frequency proxy | MEPS `RXQUANTY / RXDAYSUP` for oral solids (units/day, binned 1, 2, ≥3) | Drug-level median; **proxy only**, not a dosing regimen |
| Chronic vs acute | see below | Per ingredient |
| Specialty | Part D formulary specialty tier (plan-specific; drug-level = % of formularies placing it on specialty tier) **and** MEPS cost per 30-day supply above the CMS specialty-tier threshold for that year | Per ingredient |

**Chronic (maintenance) flag**, per ingredient. Both must hold:
1. **Clinical:** the Multum level-2/3 class is on a reviewed maintenance list (`src/saa/features/chronic_classes.yaml`), e.g. antihypertensives, statins, antidiabetics, antidepressants, antiepileptics, thyroid, anticoagulants, inhaled controllers, DMARDs/biologics, antiretrovirals, osteoporosis agents. Excluded: anti-infectives (except HIV/HCV/TB), acute analgesics, PRN rescue agents (e.g. short-acting β-agonists, triptans), topical short courses, vaccines.
2. **Empirical:** across pooled MEPS person-ingredient-years, median fills ≥ 3 **and** median total days supplied ≥ 90.

Disagreements between (1) and (2) get listed in the docs and resolved by hand. Persistence models use chronic ingredients only. Acute drugs still count toward OOP/cost descriptives.

**Minimum sample size per class**
- A class is reported on its own if it has **≥ 200 unweighted MEPS persons with an eligible chronic episode** (pooled 2019–2024). Otherwise it is rolled up L3 → L2 → L1. If L1 still fails, it goes to "Other chronic".
- **Class-specific models** (approach 2 in section 6) additionally need **≥ 50 outcome events** in the class. Classes below that are covered only by the pooled and hierarchical models.
- **Survey-weighted estimates** follow AHRQ reliability guidance: suppress if unweighted n < 100 or relative standard error > 30%.
- Expected result, to confirm in Phase 1: about 25–45 reportable classes.

---

## 5. Label definitions (Track A)

Notation: an **episode** is a person × ingredient, followed within one panel (rounds 1–5, about 2 years). Time unit = MEPS round.

**Eligibility:** person in scope for all rounds observed, ingredient is chronic, and `RXDAYSUP`/payments are not missing. Persons who die or become institutionalized are censored at their last in-scope round.

**L1: Non-persistence (primary label, new starts only)**
- *New start (revised after Phase 1; start month is missing on ~2/3 of records):* the first purchase of the ingredient in the panel is in rounds 2–3 (round 1 serves as a washout, so prevalent users are excluded), **and** `RXBEGYRX`, when reported, is ≥ the panel's first data year. Start time = the start of the first-purchase round, using that round's calendar dates from the longitudinal file. `RXBEGMM`, when present, refines it. Requiring a round-1 washout costs sample but avoids treating long-term users as new.
- *Non-persistent = 1* if the ingredient has **no purchase in any later round** through round 5 (or the person's last in-scope round).
- Strict ingredient-level non-persistence is the **primary label** (decision D2).

**L1b: Episode outcome and within-class switching (secondary metric, decision D2)**

Each new-start episode gets one of four mutually exclusive outcomes at end of follow-up:

| Outcome | Rule |
|---|---|
| **Persistent** | Index ingredient purchased in a later round |
| **Switched within class** | Index ingredient not purchased again, **and** a *different* ingredient in the same Multum L2 class is first purchased in the same or a later round (its `RXBEGYRX/MM` falls on or after the index start) |
| **Switched across class, same condition** | Not persistent, no within-class switch, but a new ingredient in another class is linked (via CLNK) to the same CCSR condition category as the index drug |
| **Discontinued** | None of the above |

- *Switch rate* = switched-within-class ÷ (all non-persistent), and ÷ all episodes. Reported by Multum class (L2/L3) **and by condition** (CCSR category via the condition-event link). Survey-weighted, with CIs. Small-cell rules apply.
- Answers: "in which classes and diseases is apparent non-persistence really a switch?" This matters for patient services, because a switch is a clinical decision, not a lapse, and should be excluded from discontinuation outreach.
- Caveats: round-level timing means a switch and a stop in the same round can't be ordered. The CLNK link depends on household-reported conditions, which may be incomplete.
- *Survival form:* time = rounds from start to last round with a purchase. Event = no further purchases. Interval-censored, because we only know the round. Modeled as a discrete-time hazard (pooled logistic) plus lifelines interval-censored Weibull/Cox for comparison.

**L2: Low adherence proxy (prevalent and new users, person × ingredient × calendar year)**
- `DSR = min(1, Σ days_supplied / days_at_risk)`, where `days_at_risk` = days in the year the person was in scope, from the start of the first-purchase round for users who started that year.
- *Days supplied is "don't know" (−8) on 25–31% of purchases* (Phase 1). Those are imputed in silver: the person's own units/day for the same ingredient in other fills, else the NDC-level median units/day, applied to `RXQUANTY`. Every imputed value is flagged.
- *Low adherence = 1* if DSR < 0.8. Requires ≥ 2 purchases in the year.
- This is an **MPR-style days-supply ratio, not true PDC.** Without fill dates we can't remove overlapping supply, so it is biased upward and we treat it as a proxy. A sensitivity run excludes person-ingredient-years with any imputed days supplied (ours or AHRQ's `IMPFLAG`).

**L3: Cost-related burden**
- *Primary (drug level, decision D3):* OOP share = Σ `RXSFyyX` / Σ `RXXPyyX` for the person × ingredient × year. High = **≥ 0.5** (the patient pays at least half).
- *Descriptive only:* annual Rx OOP as % of family income, used in class profiles, not as a label.
- *Continuous exposure for causal work:* OOP per 30-day-equivalent fill = `RXSFyyX × 30 / RXDAYSUP`, in constant 2024 dollars (CPI-U).

> **Domain note:** Industry PDC uses exact fill dates and days' supply over a fixed window (PQA standard). Persistence is usually "no gap > 60/90 days". MEPS can't support gap rules, so we use the closest round-based analogue and say so clearly. With real SP/claims data these definitions are one-line swaps (see README mapping).

---

## 6. Modeling plan (summary by phase)

**Phase 2: pipeline.** DuckDB medallion: `raw` (zip/csv), `bronze` (typed Parquet, one per source file), `silver` (conformed: NDC↔RxCUI↔ingredient↔class, person-round grid), `gold`:
- `person_drug_episodes` (MEPS; never exported)
- `plan_drug_access` (formulary × cost share × pharmacy network)
- `prescriber_drug_volume` (NPI × ingredient × year + specialty, state)
- `county_access_context` (SVI, HPSA, plans available)
- `class_profile` (aggregated; exportable)

SQL is written in portable ANSI style (no DuckDB-only syntax in gold models), and data-quality tests (row counts, key uniqueness, mapping coverage, value ranges) live in `sql/tests/` and run via pytest.

**Phase 3: person-level models (L1, L2, L3)**
- Logistic regression (baseline) → LightGBM. Grouped CV by person, with panel-wise temporal holdout (train panels 24–27, test panel 28). Report AUROC, AUPRC, calibration (reliability curve, Brier), lift at top 10%/20%.
- Survival: discrete-time hazard + Cox/Weibull. Report KM-style curves by class / payer / OOP band (survey-weighted).
- SHAP for global and per-class drivers.
- Survey weights: **prediction models fit unweighted** (we want individual risk). **Population estimates** (rates, curves, class profiles) use `PERWT`/longitudinal weights with `VARSTR`/`VARPSU` via Taylor linearization (samplics). Weighted-vs-unweighted model fits are compared as a sensitivity check, with notes on what each answers.
- **Cross-class comparison:** (1) pooled model with class + class × driver interactions; (2) per-class models (classes meeting the event threshold); (3) hierarchical logistic with random intercepts and slopes by class (bambi/PyMC; statsmodels `BinomialBayesMixedGLM` as a fast fallback). A driver counts as **universal** if its slope has the same sign and its 90% interval excludes 0 in ≥ 80% of classes, and as **class-specific** if the random-slope SD is materially > 0.

**Phase 3b: cross-class correlations.** Class profile table (survey-weighted): persistence, median time-to-non-persistence, DSR, OOP/fill, OOP share, brand share, payer mix; plus Track B class aggregates (% formularies with PA, % with ST, mean tier, % on specialty tier).
- Spearman matrix with bootstrap CIs and Benjamini–Hochberg FDR at q = 0.10.
- Partial correlations (e.g. PA% vs persistence | OOP, brand share).
- Within-person: persons with ≥ 2 chronic classes. Person random-intercept model plus pairwise phi coefficients for the most common class pairs.
- Cost sensitivity: Δ persistence per +$10 OOP/30 days by class, from hierarchical random slopes. Classes ranked with uncertainty.
- **Switching (L1b):** switch rate by class and by condition. A stacked bar shows persistent / switched within class / switched across class / discontinued for each class. Switch rate is added to the class profile, and the clustering is rerun with "true discontinuation" (non-persistence minus switches) to see whether the archetypes change.
- Clustering of classes (standardized metrics, Ward + k-means, k by silhouette; UMAP for display only), with named archetypes.

**Pre-specified primary hypotheses** (everything else is labelled exploratory):
- **H1:** Higher OOP per 30-day fill → lower persistence, at person level within class.
- **H2:** Formulary restrictiveness (PA/ST%) is negatively associated with class persistence after adjusting for OOP and brand share (class level, Medicare subset).
- **H3:** Cost sensitivity is larger for classes treating asymptomatic conditions (lipids, hypertension) than symptomatic ones.
- **H4:** Injectable/specialty classes face more PA/ST but don't have proportionally lower persistence ("restricted but persistent").

**Phase 4: causal levers**
- *Affordability:* EconML `CausalForestDML` / `LinearDML`. Treatment = OOP per 30-day fill at start. Outcome = L1. Confounders = age, sex, income, insurance, health status, comorbidity count (Conditions file), region, year, class, brand, route. Report CATEs by class / insurance / income band / age, and **which classes would gain most from copay support**. Sensitivity: omitted-variable-bias bounds (DoubleML sensemakr-style), placebo outcome, trimming for positivity, and excluding 2020.
- *PA / access:* Track B panel of ingredient × state × year. Exposure = share of Part D formularies requiring PA/ST. Outcome = claims per beneficiary and prescriber count. Two-way fixed effects (ingredient + year, with plan-type / region / specialty controls) so we use **within-drug changes in restriction over time**. Event-study around drugs gaining or losing PA. Note: CMS data doesn't show *new starts*, so "new-start patterns" are approximated by prescriber counts and beneficiaries per prescriber. Flagged as a limitation.

**Phase 5: Access Friction Score and prioritization**
- AFS(plan × drug) = weighted z-score of PA, ST, QL, tier, estimated beneficiary cost share, and pharmacy-network breadth. Weights come from PCA, with a transparent equal-weight version alongside. Rolled up to class and to county × class (plans available per county via the geographic locator, plus SVI).
- Early warning: prescribers/regions with high specialty volume × high friction.
- Optimization (PuLP): choose prescribers/territories under FRM capacity (visits per FRM per quarter) to maximize expected patients helped = volume × friction × assumed uplift (a parameter swept 5–20%). Compared against a top-volume baseline.

**Phase 6–9:** PSI drift across MEPS years and SPUF quarters; subgroup performance by payer, income, race/ethnicity and region; MLflow (local); MODEL_CARD/GOVERNANCE; Power BI export + DAX spec; Streamlit; Databricks Asset Bundle + Snowflake DDL; README/DOMAIN_PRIMER; CI.

**No LLM explainer (decision D8).** Instead, Phase 7 adds a **plain-language overview of the analysis**: `docs/OVERVIEW.md`, mirrored as the Streamlit landing page. One page for a non-technical reader (e.g. a patient services director) covering:
- the question
- the data and its limits
- 5–7 headline findings, each with one chart
- what a hub or FRM team would do differently
- what would change with real hub/SP/claims data

---

## 7. Phase deliverables checklist

| Phase | Deliverable | Done when |
|---|---|---|
| 1 | `saa ingest` downloads + checksums all sources; bronze Parquet | All files present; variable presence check passes for every MEPS year |
| 2 | Silver/gold SQL + DQ tests; crosswalk coverage report | ≥ 95% mapping coverage; DQ tests green |
| 3 | Person models + survival + SHAP + cross-class comparison | Metrics table + per-class driver table in `docs/` |
| 3b | Class profile, correlations, clusters | Heatmap, archetypes, cost-sensitivity ranking |
| 4 | Causal estimates + sensitivity | CATE table + limitations section |
| 5 | AFS, early warning, optimizer | Uplift vs naive ranking quantified |
| 6 | Drift, fairness, MLflow, model card, governance | Docs complete |
| 7 | Power BI exports + MODEL_SPEC + Streamlit + plain-language OVERVIEW | App runs locally; OVERVIEW readable by a non-analyst |
| 8 | Databricks bundle, Snowflake DDL | Optional |
| 9 | README, primer, CI | `uv run saa all` from a clean clone |

---

## 8. Data governance (MEPS DUA and repo rules)

- MEPS public-use files carry AHRQ's data use agreement (Section 308(d) of the Public Health Service Act). Data are for statistical analysis only. No attempt to identify individuals; no linkage to other data to identify anyone; if an identity is discovered by accident, make no use of it and notify AHRQ. The exact DUA text gets quoted into `docs/GOVERNANCE.md` in Phase 1 from the file documentation.
- `data/` is gitignored. Raw files are fetched by scripts only.
- Only **aggregated** tables leave `data/`. Every exported cell needs **≥ 11 unweighted persons** (MEPS) and follows AHRQ reliability rules (n ≥ 100, RSE ≤ 30%) for published weighted estimates. A pytest gate checks every file in `powerbi/data/` and `docs/figures/`.
- No person-level MEPS rows in notebooks' committed outputs (nbstripout pre-commit).
- CMS prescriber data is public by NPI. We still present prescriber targeting as a demonstration and don't single out individual named clinicians in the README.

---

## 9. Risks and mitigations

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Small classes** | Unstable rates; per-class models overfit | 200-person / 50-event thresholds; roll-up; hierarchical partial pooling; report intervals, not points |
| **Multiple comparisons** | 30+ classes × many metrics → false "findings" | 4 pre-specified hypotheses; BH-FDR on the correlation matrix; exploratory results labelled |
| **Ecological fallacy** | Class-level MEPS ↔ CMS correlations say nothing about individuals | Never phrased as individual effects; person-level analyses use MEPS-only variables; caveat box on every class-level chart |
| **Population mismatch** | Part D formulary = Medicare (65+/disabled); MEPS = all ages/payers | Primary class-level join uses MEPS **Medicare-covered subset**; all-payer as sensitivity |
| **Part B blind spot** | Many biotech specialty drugs are physician-administered (Part B), so they're absent from Part D formularies/prescriber files and largely from MEPS PMED | **Scope is pharmacy-benefit drugs only (decision D7).** Stated in README and OVERVIEW; Part B is listed as future work |
| **Few class-level observations** | n ≈ 30–45 classes → wide CIs, low power | Bootstrap CIs; emphasize effect sizes; person-level models carry the main inference |
| **Round-level timing** | No fill dates → coarse persistence, DSR not true PDC | Discrete-time / interval-censored survival; DSR named as a proxy; sensitivity to definitions |
| **Recall and imputation in MEPS** | Household-reported purchases; imputed days supply and payments | Sensitivity excluding imputed records; compare with published MEPS totals |
| **COVID years (2020–21)** | Utilization shocks, response-rate drops | Year fixed effects; sensitivity excluding 2020 |
| **Unmeasured confounding (Phase 4)** | OOP tied to plan design, income, brand choice | DML with rich controls; sensitivity bounds; language limited to "associated with" / "estimated effect under assumptions" |
| **Survey design misuse** | Unweighted rates misstate the population; pooled years need common strata | Weights for all population estimates; pooled variance file; weights divided by number of pooled years |
| **Name matching (prescriber file)** | Drug-name strings → ingredient errors | RxNav match + reviewed override CSV; coverage report by claims volume |
| **Survivor/eligibility bias** | New-start requirement shrinks n; prevalent users differ | Report both new-user (L1) and prevalent-user (L2) analyses separately |

---

## 10. Decisions log

| # | Topic | Decision (2026-12-02) |
|---|---|---|
| D1 | Years / COVID | Report every headline result both **with** and **without** 2020 (section 2) |
| D2 | Persistence label | Strict same-ingredient refill is primary; add a **within-class switch metric** by class and condition (L1b) |
| D3 | Cost-burden label | Drug-level OOP share ≥ 0.5 |
| D4 | Class threshold | ≥ 200 persons / ≥ 50 events as a starting point; revisit after Phase 1 counts |
| D5 | Formulary snapshots | Every SPUF quarter, 2019 Q1 → latest |
| D6 | Enrollment weighting | Enrollment-weighted (CPSC) primary, unweighted secondary (section 2) |
| D7 | Part B | Out of scope; pharmacy-benefit drugs only |
| D8 | LLM explainer | Dropped; replaced by a plain-language `docs/OVERVIEW.md` + Streamlit landing page |
| D9 | Task runner | GNU make isn't installed (and WSL has no Linux distro), so the **`saa` CLI is the primary runner** (`uv run saa all`), which works the same in PowerShell, Git Bash and CI. The Makefile stays as an optional thin wrapper |
| D10 | License | MIT. Commits use the GitHub no-reply identity, set repo-locally |

---

## 11. Findings that change the plan (Phases 1–9)

| Finding | Impact | Change |
|---|---|---|
| `RXBEGMM` (start month) is "cannot be computed" (−15) or missing on 65–70% of purchases; `RXBEGYRX` is missing on 15–18% | Can't build new starts from start dates alone | New start = first purchase in rounds 2–3 with a round-1 washout (§5) |
| `RXDAYSUP` = −8 ("don't know") on 25–31% of purchases | DSR would drop a quarter of fills | Impute from units/day; flag; sensitivity without imputed (§5) |
| Longitudinal files carry calendar start/end month for all 5 rounds | Better time resolution than round numbers | Survival time in months between round boundaries (still interval-censored) |
| 2024 PMED already includes Panel 29 (rounds 1–3) | Panel 29 has no year-2 data yet | Panel 29 excluded from persistence; kept for calendar-year metrics |
| CPSC enrollment is published at a stable URL only from Feb 2020 | No enrollment weights for 2019 formulary quarters | 2019 quarters report the unweighted metric only |
| SPUF plans use SSA county codes | Need FIPS to join SVI/HPSA | SSA → FIPS crosswalk taken from the CPSC enrollment file (both codes present) |
| SPUF zips are ~2.5 GB, ~90% of it the pharmacy-network file | 31 quarters ≈ 77 GB to download | Members are read straight from the remote zip; networks reduced to per-plan and per-ZIP summaries (a few hundred KB per quarter) |
| Some CMS/HRSA files are Windows-1252 or have ragged rows | Strict CSV reads fail | Converter transcodes and pads; bronze keeps all values as text |
| Not every SPUF component exists every quarter: indication-based coverage starts 2020Q1, insulin cost 2023Q4, partial-gap coverage ends 2024Q3 (the 2025 Part D redesign removed the coverage gap) | Trend charts for those components cover shorter windows | Gold tables carry a per-quarter availability flag; the core formulary/PA/ST/tier metrics use all 31 quarters |
| Older SPUF inner zips use Deflate64; DuckDB 2.0.1 occasionally crashes on the ~24 GB network aggregation | Ingest stopped mid-run | `inflate64` reader with CRC check; one retry on a fresh connection (both tested) |
| SPUF release quarter ≠ plan year: each Q4 release already describes next year's plans (`CONTRACT_YEAR`) | A "2024Q4" formulary is a 2025 formulary | Silver/gold carry both `release_quarter` and `contract_year`; Q4 releases are weighted with the following February's CPSC enrollment (Phase 2) |
| CPSC has no plan segment; MA plans list counties, PDPs only a region | Weights and service areas need rules | Contract-plan enrollment split evenly across segments; PDPs expanded to every county in their PDP region via the geographic locator (Phase 2) |
| MEPS `RXDRGNAM` holds only ~820 Multum generic names | Usable as a fallback key | NDC → RxCUI → ingredient is primary; the generic name is the fallback when the NDC is missing (−15) or unknown to RxNorm (Phase 2) |
| AHRQ masks ~6% of MEPS purchases (NDC withheld, name replaced by the Multum class name) and ~3% are supplies with no class | Raw MEPS ingredient coverage is 90.7%, below the 95% target | `record_type` (drug / masked / supply / unmapped). The 95% target is measured on identifiable drug records (99.8% mapped); masked records keep their class for class-level counts but can't form ingredient episodes (Phase 2) |
| Many Part D drugs (specialty, low volume, masked in MEPS) never appear in MEPS, so they have no Multum class | Only 60% of formulary rows had a class | Class borrowed via ATC: modal Multum class of MEPS drugs sharing an ATC4 code, then ATC3, then ATC2 (`class_source`). Formulary class coverage 93%; ATC3/ATC2 fallbacks are coarse, so class-level CMS metrics can restrict to meps/component/atc4 (Phase 2) |
| Fuzzy RxNav name matches are unreliable for MEPS fallback names (they're class names) and occasionally wrong for CMS names | Wrong ingredients would enter Track B volumes | MEPS names use exact matches only; CMS fuzzy matches need ≥ 50% word overlap or a shared 4-letter stem, otherwise rejected and listed for review; reviewed fixes in `name_overrides.csv` (Phase 2) |
| Chronic-flag rules disagree for 22 common ingredients (e.g. bupropion is often coded as smoking cessation) | Wrong eligibility for persistence models | Hand-reviewed decisions in `chronic_ingredient_overrides.csv`, shown in MAPPING_COVERAGE.md (Phase 2) |
| Unweighted, pooled: 14.6k chronic new-start episodes with follow-up (30% non-persistent, about half of those switch); 52% of chronic person-drug-years have DSR < 0.8 | DSR looks low against claims-based PDC norms | Expected for a round-level, household-reported proxy (mid-year stops count as low adherence); Phase 3 checks it against prevalent-user and imputation sensitivity runs before modelling |
| Annual DSR: 2–3 fills of 90 days give 0.49–0.74, and anyone who starts or stops mid-year scores low (52% "low adherence"; 88–90% of 2–3-fill person-years) | The annual measure mixes non-persistence with under-filling | **L2 revised (Phase 3):** adherence among *continuing users* only (in scope all 5 rounds, fills in round 1 and round 5, ≥ 3 fills) over the ~24-month panel window, so 90-day-fill timing averages out. New gold table `person_drug_adherence` (21.9k rows, 39.7% low). The annual DSR stays in `person_drug_years` for description. Panel 24's rounds were stretched by COVID (25–27-month window) |
| OOP or cost *per 30 days* divides by days supplied, which is also the DSR numerator | Under-reported days make a person look both costly and non-adherent. The first L2 run showed a "universal" OOP effect that was partly mechanical | L2 uses OOP *share* (paid ÷ total, independent of days) as its cost feature and driver. Guarded by a unit test. L1 keeps OOP/30d at the index fill (its label is refill presence, not days) |
| Race/ethnicity was among the strongest L1/L2 coefficients | An outreach model shouldn't score people by race | Race/ethnicity is not a model input; it's kept in the frames for subgroup audits (Phase 6) |
| L1 drivers include `fill_90d` (90-day index fill) and `rounds_followed` | Partly structural: a 90-day start needs fewer refills in the window, and a later start has less follow-up | Both kept and named as structural in MODEL_RESULTS; survival models handle follow-up properly |
| Interval censoring (round-level stop time) | lifelines' Cox doesn't support interval censoring | Weibull AFT fit with interval censoring, plus a discrete-time pooled logistic hazard (person-clustered SEs). KM curves use the interval midpoint, as point estimates; design-based CIs come in 3b |
| bambi/PyMC is heavy on Windows | Slow install and sampling for the hierarchical model | statsmodels `BinomialBayesMixedGLM` (variational Bayes; the plan's named fallback). "Class-specific" requires both a significant interaction LRT (BH q < 0.10) and a random-slope SD ≥ 0.10, because the VB slope-SD prior alone can't separate a real spread from the prior |
| Survival "stopped" (no purchase after the last-fill round) is broader than L1 (no refill at all) | 55% vs 30% event rate | Reported as a separate "time to last fill" view, not as L1 |
| L2 discrimination is weak (test AUROC 0.57) | Survey covariates explain little of who under-fills | Reported as is. L2 is used for drivers (branded products, low income), not for targeting |
| MEPS public files carry per-year variance strata, which cannot be pooled across years | Pooled 2019–2024 class estimates would understate or misstate SEs | Class profiles use the pooled variance structure file (HC-036: `STRA9624`/`PSU9624`, panels 22–29) with Taylor linearization, implemented in `saa.classes.survey` and checked against samplics in a unit test |
| Most of the 43 profiled classes have under 100 new starts, and some small proportions have RSE > 30% | Many cells can't be published under the AHRQ rule | Published tables blank unreliable cells. Correlations and clustering use any estimate with n ≥ 100 (an RSE rule would drop real near-zero values); correlations run over 18–43 classes depending on the pair |
| The within-person random-intercept model (statsmodels VB) needed ~4.7 GB and did not finish | Phase 3b within-person analysis blocked | GEE logistic with class fixed effects and an exchangeable within-person correlation (seconds), person-bootstrap CI, plus phi coefficients for common class pairs |
| Clustering picked a k = 3 solution with antipsychotics alone in a cluster | A one-class "archetype" is an outlier, not a type | k is chosen by silhouette among solutions whose smallest cluster has ≥ 3 classes. Result: k = 2 (generic maintenance vs branded/high-tier), identical under k-means and under the switch-adjusted rerun |
| Cost sensitivity per +$10 comes from a log(1 + OOP) slope | The same $10 is a larger relative change in cheap classes, so generic classes rank as most sensitive partly by construction | Documented next to the ranking; ranks shown with intervals and P(top 5) rather than as a league table |
| SPUF PA flags include Part B-vs-D determination PAs (e.g. nebulizer solutions) | Class PA shares overstate clinical PA for some classes (bronchodilators) | Noted in CLASS_PROFILES; H2 also reported for PA and ST separately and with unweighted CMS metrics |
| H3's symptomatic/asymptomatic class grouping was written after Phase 3 class slopes were visible | Risk of fitting the grouping to the result | Grouping set on clinical grounds only, stored in `src/saa/reference/class_symptom.csv` with that note; H3 was not supported |
| Only some CCSR category names could be verified in AHRQ's DXCCSR guide | Unverified names would be guesses | `src/saa/reference/ccsr_names.csv` holds only names confirmed in the guide; other categories show as bare codes |
| Holding drug cost per 30 days, fill length and payer fixed removes about 60% of the Phase 3 OOP–persistence association | The H1 estimate mixed benefit-design OOP with drug price and payer mix | Phase 4's DML treatment is benefit-design OOP given price (the variation copay support changes). Report shows both, with the Phase 3 control set as a bridge row |
| EconML 0.17's `CausalForestDML` crashed intermittently (access violation) with parallel tree building on Windows | Forest unusable with defaults | Forest runs with `n_jobs=1` and sklearn nuisances. DML point estimates and SEs use our own cross-fitting (LightGBM, folds grouped by person) and a person-clustered final stage, because EconML's SEs aren't clustered |
| Forest heterogeneity in-sample looked strong (calibration slope ≫ 1) | In-sample CATEs overfit | Calibration uses 2-fold out-of-fold forest effects: slope ≈ 0, so no heterogeneity beyond noise. 'Who gains from copay support' is driven by how much patients pay, not by different slopes |
| SPUF formulary IDs change every contract year, and there's no CPSC file before February 2020 | Can't carry 2020 enrollment weights back to 2019 by formulary | Contract year 2019 borrows February 2020 enrollment by contract-plan (plan IDs persist) |
| Within-cell PA share barely moves (SD 0.06), and only ~100 ingredients have a clean ≥ 15-point jump | Low power for the PA design | Report TWFE plus a stacked event study and state what can and can't be ruled out. Primary panel uses all mapped ingredients; chronic-only is a sensitivity |
| Plans added PA to GLP-1 agonists in 2024 as demand surged, and claims rise before PA is added in general | Reverse causality biases PA estimates toward zero | GLP-1 exclusion as a pre-specified sensitivity; event-study leads reported; the TWFE estimate is read as conservative |
| Some ATC-fallback class labels are wrong (e.g. a biologic labelled 'antiadrenergic') | Class × year effects and event labels would use bad classes | Class labels only when `class_source` is meps, component or atc4; others are 'unclassified' |
| The SPUF "any version" PA flag (`pa_any`) marks a generic as restricted when only one niche product is (e.g. duloxetine via Drizalma, trazodone ER) | Common generics looked like new PA targets in the early warning | Phase 5 uses `pa_all` / `st_all` / `ql_all` (every version restricted). Phases 3b and 4 keep `pa_any` as primary and now also report `pa_all` (next row) |
| Step therapy is rare (0.7% of formulary-drug rows) and pharmacy-network breadth barely varies by drug | Neither loads on the first principal component of friction | PCA weights give them zero (negative loadings clipped); the equal-weight AFS keeps them |
| Specialty AFS varies little across counties (SD 0.04) because national PDPs and large MA sponsors use one formulary everywhere | A geographic friction map says little | Phase 5 reports friction by drug and class; county values go to Power BI only for context |
| Contract year 2019 has no CPSC enrollment | No enrollment-weighted AFS for 2019 | AFS covers contract years 2020–2026; 2024 is the reference year (the latest with prescriber data) |
| PuLP 4 bundles no solver and dropped `LpVariable.dicts` / `LpStatus` | The CBC-based recipe fails | Variables created through `prob.add_variable`; HiGHS via `highspy` (the `optimize` extra). A unit test checks the MIP against brute force on small cases. The 0.01% optimality gap means patient totals can move by a few hundred between runs |
| L1 under-predicts non-persistence in the test panel (observed / expected 1.13) while input PSI stays below 0.05 | Concept drift that input monitoring can't see | Monitoring tracks observed / expected by panel and by group, not only PSI; L1 recalibration is a precondition for use (MODEL_CARD) |
| A single top-20% cut-off on L1 catches 71% of non-persistent 18–44-year-olds and 14% of those 65+ | Outreach would skip the Medicare-age core of most hub populations | Within-group capacity reported as the mitigation (TPR gap 56 → 6 points for 2 points fewer events caught); made a governance rule |
| MLflow 3 serializes sklearn models with skops and rejects `numpy.dtype` as untrusted | Logging the logistic pipeline failed | `skops_trusted_types=["numpy.dtype"]`; tracking uses a SQLite store in the data directory |
| The Phase 6 overall calibration trigger (0.85–1.15) did not fire on L1's 1.13, although the report said it did; the hand-written trigger summary also missed subgroup triggers | The monitoring summary was wrong | Phase 7: trigger set to ±10% (0.90–1.10, a common tolerance; tightened after seeing the data, so stated here) and the list of firing triggers is computed (`saa.monitoring.triggers`), not written by hand |
| SVI 2022 uses Connecticut's 9 planning regions; CPSC enrollment still uses its 8 old counties | CT drops out of the county AFS × SVI table (3,122 counties) and had a blank state label in Phase 5 state tables | State labels come from a fixed FIPS map (`config.STATE_POSTAL`); county-level CT values stay missing (no 1:1 crosswalk) |
| Estimated OOP per 30 days has a PSI of 0.12 vs contract year 2024 by 2026 | The Phase 5 AFS (z-scored on 2024) is drifting | Re-base trigger in MONITORING.md; re-basing left for when 2025 prescriber data arrive |
| No Databricks workspace or Snowflake account is available | Phase 8 can't be tested live | Bundle and DDL validated offline (`tests/test_platforms.py`: structure, CLI-command check, sqlglot parse and transpile, views run in DuckDB against the marts); PLATFORMS.md says so |
| DuckDB needs a real file system, and MEPS person-level files must not reach shared storage | A Spark-native rewrite or a Unity Catalog volume as the data directory would not fit | Databricks job runs the CLI on a single-node cluster with the data directory on local disk; only CMS gold and the gated marts are published |
| The foreign-key check found two drug classes in `dim_ingredient` / `fact_class_year` with no `dim_class` row (gated on 2024 claims; one class had none) | Power BI would show them under a blank class | `dim_class` gated on formulary listings (as `dim_ingredient` is); class-keyed copies filtered to `dim_class` (7 `fact_class_year` rows for decongestants dropped) |
| On Python 3.11 the lockfile resolves PuLP 3.3 (PuLP 4 needs 3.12), whose `solve()` returns an int status code | The FRM solver crashed on 3.11, which the project claims to support; local runs on 3.12 never showed it | Found by the first CI run (Ubuntu and Windows, 3.11 and 3.12); the solver now reads the status in both forms. Mypy on 3.11 also needed `pulp` in the untyped-module list |
| The Phase 9 clean-clone run reproduced every CMS output and MEPS class profile exactly, but not the LightGBM and DML results. DuckDB returns join results in no fixed order, and row order fed GroupKFold folds and LightGBM bagging. The FRM MIP also hit its 120 s limit at 25 FRMs and returned a plan below the greedy bound | Phase 3–6 numbers were one draw among several close ones; the 25-FRM gain read +29% instead of +32% | Model frames sorted on every column, LightGBM `deterministic`, FRM time limit 900 s (hardest solve about 50 s) with a warning if not optimal, exports sorted. Two reruns now match byte for byte. Quoted numbers updated; every headline held (L1 AUROC 0.664 → 0.662; age TPR gap 55 → 56 points; copay cap 42 → 40 per 1,000 anticoagulant starters; OOP effect still +0.7 points per $10) |
| Rerunning Phases 3b and 4 with `pa_all` (PA only when every listed version is restricted): the Phase 4 panel gives −2.3% claims per +10 points (CI −5.0% to +0.6%) vs −1.6% with `pa_any`, but the Phase 3b class-level H2 link falls from −0.66 (supported) to −0.34 (CI −0.71 to +0.21) | H2 rests on any-version PA. Under `pa_all` no Medicare-profiled class exceeds 3.3% PA, so the class test has little variation. Not driven by bronchodilators' Part B-vs-D PAs alone (−0.63 without them) | Both definitions reported in CLASS_PROFILES and CAUSAL_RESULTS; README headline reworded: classes where some versions need PA have lower persistence, but the data can't show that unavoidable PA does. Phase 4's within-drug panel is the main PA evidence |
