# Model card: patient-services risk models (L1, L2, L3)

Last updated 2026-12-08 (Phase 6). Numbers come from [MODEL_RESULTS.md](MODEL_RESULTS.md) (Phase 3) and [MONITORING.md](MONITORING.md) (Phase 6). The rules for using these models are in [GOVERNANCE.md](GOVERNANCE.md).

> **Portfolio models on survey data.** These models show how a patient-services team would build, check and govern risk scores. They are trained on a public household survey, not on hub, specialty-pharmacy or claims data, and they are not validated for any real program.

## Models

| | L1 non-persistence | L2 low adherence | L3 cost burden |
|---|---|---|---|
| Predicts | No refill after the start round of a new chronic drug | Days supplied < 80% of a ~2-year window, among continuing users | The person paid ≥ 50% of the drug's total cost in the year |
| Unit | Chronic new-start episode | Continuing person-drug | Chronic person-drug-year |
| Rows (persons) | 14,553 (8,228) | 21,937 (9,291) | 224,642 (37,546) |
| Event rate | 29.6% | 39.7% | 35.4% |
| Model | LightGBM (primary), L2-penalized logistic regression (baseline) | same | same |
| Registered as (local MLflow) | `saa-L1-lightgbm` | `saa-L2-lightgbm` | `saa-L3-lightgbm` |

Inputs: age, sex, region, income, insurance, self-rated health, number of conditions and chronic drugs, drug class (Multum level 2; classes with < 200 persons pooled), route, branded product, payer flags, and cost (L1: OOP and total cost per 30 days at the index fill plus OOP share; L2: OOP share only; L3: drug cost per 30 days and number of fills). L1 also uses fill length and rounds of follow-up, which are partly structural (MODEL_RESULTS.md). **Race/ethnicity is not an input**; it is used only for the subgroup audit.

## Intended use

- **Ranking outreach.** Order patients for a proactive call, adherence support or a benefits check, so limited staff time reaches the people most likely to need it first.
- **Finding drivers.** Show which patient and drug factors go with non-persistence, low adherence and cost burden, to design programs.
- **Method demonstration** for a hub or specialty-pharmacy data science team.

## Out of scope

- **Never to deny, delay or reduce support,** copay assistance, free drug or any benefit. A low score means "not first in the queue", never "not eligible".
- Not for clinical decisions, coverage decisions or pricing.
- Not for individual predictions on real patients without retraining and validating on that program's own data.
- Not for physician-administered (Part B) drugs, which MEPS covers poorly (decision D7).
- Not for scoring by race/ethnicity or any protected characteristic.

## Training and evaluation data

- **Source:** AHRQ MEPS Household Component public-use files 2019–2024 (Prescribed Medicines, Full-Year Consolidated, Longitudinal, Conditions). Public, de-identified, under the AHRQ data use agreement (GOVERNANCE.md).
- **Split:** train on panels 24–27, test on panel 28 (L3, a calendar-year label, also on panel 29). Five-fold cross-validation grouped by person within the training panels.
- **Weights:** models fit unweighted (individual risk); a survey-weighted fit is a sensitivity check. Population estimates elsewhere use survey weights.
- **Label definitions:** PLAN.md section 5. Persistence and adherence are measured at survey-round level from household-reported fills, which is coarser than pharmacy claims.

## Performance (held-out test panel, LightGBM)

| | AUROC (95% CI) | AUPRC | Brier | Calibration slope | Lift, top 10% | Observed / expected |
|---|---|---|---|---|---|---|
| L1 | 0.662 (0.645–0.681) | 0.478 | 0.202 | 1.01 | 1.82× | 1.13 |
| L2 | 0.564 (0.543–0.584) | 0.452 | 0.237 | 0.81 | 1.23× | 1.01 |
| L3 | 0.824 (0.818–0.829) | 0.697 | 0.161 | 1.03 | 2.30× | 0.95 |

Logistic regression is within 0.01 AUROC for L1 and L2 and 0.04 below LightGBM for L3. Results hold when 2020 is excluded and when rows with imputed days supply are dropped (MODEL_RESULTS.md).

**How to read this:** L3 ranks cost burden well, because cost burden follows from drug price, insurance and income. L1 ranks well enough to order an outreach list: the top decile has about twice the base rate. It is not good enough to decide anything about an individual. L2 is weak and is used for drivers, not targeting.

## Subgroup performance

Full tables are in MONITORING.md section 1. On the L1 test panel:

- **Ranking quality is similar across groups.** Group AUROCs run from 0.61 to 0.71, and every group's interval overlaps the overall one.
- **Calibration is shifted for everyone in the same direction** (observed / expected 1.06–1.28 across groups with n ≥ 100), mostly the panel drift below. Hispanic patients (1.28) and the 'other' group (1.26) sit about 13% above even the shifted overall rate, so calibration by group must be rechecked after the overall recalibration.
- **Who a list reaches depends strongly on age.** With one cut-off at the top 20% of risk, the list catches 71% of non-persistent 18–44-year-olds but 14% of those 65+, because younger starters really are at higher risk. The gap by insurance is 18 points (public-only lower) and by race/ethnicity up to 35 points (the 'other' group, n = 100, is lowest; Black patients 25% vs White 32%).
- **Mitigation:** taking the top 20% within each age group cuts the TPR gap from 56 to 6 points and catches 30% instead of 32% of all events. Programs serving mostly Medicare-age patients should set capacity by age band or payer rather than use one global cut-off.
- **L3:** the list catches 11% of high-burden public-only patients vs 53% of privately insured ones. This mostly reflects real need, but an assistance program should check that low-income Medicare patients are not crowded out.

These are unweighted numbers on one test panel, with wide intervals for small groups.

## Drift and monitoring

- **Inputs are stable:** no feature has a PSI above 0.05 between the training panels and the test panel, and the risk score's PSI is under 0.01 for all three models.
- **L1's outcome drifted:** observed non-persistence in panel 28 is 1.13× the predicted rate, with the same inputs. This is concept drift, which input monitoring alone would miss. **Action before any use: recalibrate the L1 intercept on recent data**, then monitor outcomes.
- **L3 drifts slowly downward** (observed / expected 0.92 in panel 29), possibly as the Part D redesign lowers what Medicare patients pay (panel 29 covers 2024, the first year without catastrophic-phase coinsurance). Watch it as 2025–2026 data arrive.
- **Formulary design** (CMS, used by the Phase 5 Access Friction Score) changes at each contract year. Estimated OOP per 30 days has shifted enough since 2024 (PSI 0.12) that the friction score is due for re-basing.

Triggers and actions are listed in MONITORING.md: score PSI > 0.10, any feature PSI > 0.25, observed / expected outside 0.90–1.10, subgroup observed / expected outside 0.80–1.25, subgroup TPR gap > 20 points at the operating cut-off, AUROC below the training CV interval. **On the current run these fire:**

- L1 calibration overall (1.13), and for Hispanic patients (1.28) and the 'other' race/ethnicity group (1.26).
- TPR gaps above 20 points for all three models by age (65+ lowest), for L1 by race/ethnicity, for L2 by region, and for L3 by income and insurance. The L3 gaps mostly reflect real differences in need (see above).
- The friction-score re-base (estimated-OOP PSI 0.12 vs 2024).

The full list is generated in MONITORING.md.

## Limitations

- **Survey, not claims.** Household-reported fills, round-level timing (each MEPS round is about 5 months), and imputed days supply for about a quarter of fills. L1/L2 labels are proxies for pharmacy-claims persistence and PDC.
- **Small test populations** for some groups (uninsured n = 71 in L1; 'other' race n = 100).
- **No hub signals.** Real programs have benefit-verification outcomes, PA status, specialty-pharmacy shipment data and call history, which would likely improve accuracy far beyond these models.
- **Pharmacy-benefit drugs only;** Part B drugs are out of scope.
- **Structural features** (fill length, rounds followed) partly encode follow-up time.
- **Causal claims are not made here.** Phase 4 estimates the effect of OOP cost and PA with dedicated designs (CAUSAL_RESULTS.md).

## Ethical considerations

- Race/ethnicity is excluded as an input but audited. Income and insurance are inputs because they are real drivers of access. They are also correlated with race, so the audit is repeated whenever the model changes.
- A model that ranks younger patients as riskier can starve older patients of proactive help if capacity is set by one cut-off. The mitigation above is part of the intended use.
- Outreach should be opt-out and explainable: staff should be able to say why a patient was contacted, using the drivers in MODEL_RESULTS.md, not a raw score.

## Versioning and reproducibility

- Code: this repo. `uv run saa models run` retrains (Phase 3); `uv run saa monitor run` audits, checks drift and logs to MLflow.
- Seed `20261208`; LightGBM with fixed parameters (`saa.models.train.LGB_PARAMS`); boosting rounds set by grouped CV.
- Trained models and the MLflow store stay in the data directory, because they were fit on MEPS persons. They are not committed or shared.
