# Domain primer: patient services and market access

This is for readers who know data science but not commercial pharma: what a patient services
team does, the terms it uses, the data it normally has, and how this repo stands in for that data
with public sources. Each section ends with where the idea shows up in the repo.

## 1. The patient journey after a prescription

```
 Prescriber writes Rx
        │
        ▼
 Benefits verification ──► Prior authorization / step therapy ──► Approved?
 (what does the plan        (the plan must agree first)              │  no ──► appeal, exception,
  cover, what will                                                   │          alternative drug,
  the patient pay?)                                                  ▼          or abandonment
                                                         First fill (retail or specialty pharmacy)
                                                                     │
                                                                     ▼
                                       Refills ── adherence (taking it as prescribed)
                                          │
                                          ▼
                                       Stays on therapy? ── persistence
                                          │  no ──► stopped (lapse), or switched (a clinical choice)
```

Patients drop out at every arrow. **Patient services** is the manufacturer-funded set of programs
that tries to keep them moving: getting the first fill approved and affordable, then keeping the
patient on therapy. Loss before the first fill is called **abandonment** (the Rx never gets
picked up); loss after it is **non-persistence**.

*In this repo:* Track A (MEPS) measures persistence and adherence after a first fill. Track B
(CMS Part D) measures the barriers before it: PA, step therapy, quantity limits, tier and cost.
Abandonment isn't visible in either public source.

## 2. The players

| Player | What it does | What data it produces |
|---|---|---|
| **Hub** | Manufacturer-funded service (often outsourced) that enrolls a new patient: benefits verification, PA support, copay or foundation referral, triage to a specialty pharmacy, nurse support | Case and status data: referral date, BV result, PA submitted / approved / denied, time to fill |
| **SP (specialty pharmacy)** | Dispenses high-cost or complex drugs, often in a limited network chosen by the manufacturer | Dispense and status feeds (shipped, on hold, discontinued, reason) sent to the manufacturer daily or weekly |
| **Payer / plan** | Insurer or Medicare Part D plan that sets the formulary | Formulary files; claims (seen by the manufacturer only through licensed data) |
| **PBM** | Pharmacy benefit manager that runs the formulary and claims for the plan | Formulary and utilization-management rules |
| **FRM (field reimbursement manager)** | Field staff who help prescriber offices with access problems: PA paperwork, appeals, coding | Call notes and visit logs |
| **Prescriber office** | Starts the PA, often through an EHR or ePA portal | Not shared with the manufacturer directly |

*In this repo:* the FRM deployment model (Phase 5) decides which prescribers and states FRMs
should cover. Hub and SP data don't exist publicly; OVERVIEW ("What would change with real program
data") says how each analysis would change with them.

## 3. Access barriers (utilization management)

- **PA (prior authorization):** the plan must approve the drug for this patient before it pays.
  Adds days to weeks before a first fill and is a top cause of abandonment.
- **Step therapy (ST):** the patient must try, and fail, one or more cheaper drugs first.
- **Quantity limit (QL):** a cap on units per period (e.g. 30 tablets per 30 days).
- **Formulary tier:** the plan's cost-sharing level for a drug. Higher tier means a higher copay
  or coinsurance. The **specialty tier** is the top and usually uses coinsurance (a percentage
  of the drug price), which makes the patient's cost grow with the list price.
- **Not on formulary:** not covered unless an exception is granted.
- **Network:** which pharmacies the plan pays, and which are "preferred" (lower cost sharing).

A drug can be listed in several versions (strengths, forms, brand and generic). Whether a
patient *must* go through PA depends on whether every version needs it or only some.

*In this repo:* `plan_drug_access` (gold) has `pa_any` / `pa_all` and the same for ST and QL.
Phase 5's Access Friction Score (AFS) combines PA, ST, QL, tier, estimated out-of-pocket cost and
pharmacy network into one z-scored number per plan × drug, weighted by enrollment. Phase 5 uses
`pa_all` (no version escapes PA), because `pa_any` made common generics look restricted when only
a niche product was.

## 4. Medicare Part D in brief

Part D is Medicare's outpatient drug benefit, run by private plans: stand-alone **PDPs** and
**MA-PDs** (Medicare Advantage plans that include drugs). Each plan has a formulary; CMS
publishes all formularies, plan cost sharing and pharmacy networks every quarter in the
**SPUF** (Prescription Drug Plan Formulary, Pharmacy Network and Pricing Information files).

Things that differ from commercial insurance and matter for patient services:

- **Manufacturer copay cards can't be used in Medicare** (federal anti-kickback law). Part D
  patients get help from independent charitable foundations or the Low-Income Subsidy (LIS)
  instead. So cost barriers bite harder in Part D.
- **The 2025 benefit redesign** (Inflation Reduction Act) removed the coverage gap and capped
  annual out-of-pocket drug costs ($2,000 in 2025, indexed after). Patients can also spread costs
  over the year (Medicare Prescription Payment Plan). A cap lowers the cost barrier for the
  most expensive drugs, but the first fills of the year can still cost a lot.
- **CMS enrollment files** give enrollment by plan and county, so formulary rules can be
  weighted by how many people they actually reach.

*In this repo:* decision D6 makes enrollment-weighted metrics primary ("what share of
beneficiaries face PA for this drug?"). The 2026 contract-year files are in scope, so Phase 5
compares 2024 and 2026 rules (early warning).

## 5. Measures

| Measure | Industry definition | How this repo approximates it, and why |
|---|---|---|
| **PDC** (proportion of days covered) | Share of days in a window with drug on hand, from exact fill dates and days' supply; overlapping supply is shifted (PQA standard). ≥ 0.8 = adherent | MEPS has no fill dates, so the repo uses a **days-supply ratio** (DSR = days supplied ÷ days at risk, capped at 1): an MPR-style proxy, biased upward. Low adherence = DSR < 0.8 with ≥ 2 fills |
| **Persistence** | Time on therapy until a gap longer than 60 or 90 days | MEPS reports purchases per interview round (about 5 rounds over 2 years). **L1 non-persistence** = a new start with no purchase in any later round. Round-based, so it can't apply a day-count gap |
| **Switch** | Stopped one drug, started another for the same condition | Within-class switch (same Multum class) and across-class switch linked to the same condition (CCSR via MEPS's condition-event link). A switch is a clinical choice and shouldn't trigger discontinuation outreach |
| **Abandonment** | Rx approved or adjudicated but never picked up | Not observable in public data |
| **Time to therapy** | Days from referral to first fill | Not observable (needs hub data) |
| **OOP share** | Patient out-of-pocket ÷ total paid | From MEPS payment variables; high OOP share = ≥ 0.5 (D3) |

*In this repo:* labels are defined in PLAN §5; results in MODEL_RESULTS and CLASS_PROFILES.

## 6. The data a real team would have

| Data | Typical source | What it adds over this repo |
|---|---|---|
| Hub case data | Hub vendor | BV results, PA outcomes and timing, abandonment, reasons |
| SP dispense data | Specialty pharmacy network | Exact fills, shipments, discontinuation reasons; true PDC and gap-based persistence |
| Longitudinal patient data | IQVIA LAAD, Komodo, Symphony (de-identified, tokenized claims) | Persistence and switching across pharmacies and payers at scale; commercial and Medicaid patients |
| Formulary data | MMIT, Fingertip | Commercial and Medicaid formularies, not only Part D; PA criteria text |
| Copay program data | Copay vendor | Uptake and accumulator / maximizer effects |
| CRM / field data | Veeva and similar | FRM visits, so an uplift can be measured instead of assumed |

The repo's public sources map onto these: MEPS stands in for longitudinal patient data, SPUF for
formulary data, Part D Prescribers for prescriber volume. The OVERVIEW lists what each real
source would change.

## 7. Commercial and governance terms

- **Copay accumulator:** a plan design where manufacturer copay assistance doesn't count toward
  the patient's deductible or OOP maximum, so the patient faces the full deductible once the
  card runs out. **Maximizer:** spreads the assistance evenly over the year. Both change how far
  copay support goes (commercial insurance only).
- **Free drug / bridge program:** drug supplied at no cost while coverage is pending or denied.
- **Gross-to-net:** the gap between list price and what the manufacturer keeps after rebates
  and patient support. Patient services spending counts toward it.
- **De-identified data:** data with direct identifiers removed (HIPAA Safe Harbor or Expert
  Determination). Still governed: re-identification and linking at the person level are
  forbidden by most data use agreements, including MEPS's.
- **Small-cell suppression:** hide counts below a threshold (CMS uses 11) so individuals can't
  be singled out. This repo applies it to every export (`governance.write_csv`).

## 8. Pitfalls this repo had to handle

- **Any-version vs all-version PA:** counting a drug as restricted when only a niche version is
  overstates barriers on common generics (PLAN §11).
- **Plan count vs enrollment:** most plans are small. Unweighted shares describe plans, not
  patients (D6).
- **Switch vs stop:** treating every non-persistent episode as a lapse sends outreach to
  patients whose prescriber changed therapy (D2).
- **Ecological comparisons:** MEPS and CMS meet only at drug class, so class-level correlations
  say nothing about individual patients (CLASS_PROFILES).
- **One cut-off for everyone:** a single risk threshold reached younger and older patients very
  unevenly (MONITORING). Capacity per group fixed most of it.
