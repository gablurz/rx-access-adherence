# Why patients stop their medicines, and where help would count most

*A one-page summary for patient-services and market-access leaders. The detailed reports are linked at the end.*

## The question

When a patient starts a new long-term medicine, what makes them stop, skip doses or struggle to pay? How much of that comes from the patient's own situation, how much from the drug, and how much from the insurance plan's rules (prior authorization, step therapy, high copays)? And if a support team (hub nurses, copay programs, field reimbursement managers) has limited people, where would they help the most patients?

## The data, and what it can't tell us

We used only public, de-identified data. There are no real patient records from any program.

- **What patients do:** the federal Medical Expenditure Panel Survey (MEPS), 2019–2024. It covers about 14,600 people starting a long-term medicine and 22,000 people already taking one, each followed for two years. People report their own prescriptions, so the timing is rough: each survey round covers about five months.
- **What plans require:** Medicare Part D formulary files for every quarter from 2019 to 2026. They show, for each plan and drug, whether prior authorization (PA), step therapy or a quantity limit applies, the cost tier, and the estimated copay. Plan enrollment by county tells us how many people each rule affects.
- **Who prescribes:** Medicare Part D prescriber data (2019–2024). It shows how many prescriptions each prescriber writes for each drug. We publish only totals by state and specialty, never individual prescribers.

**Limits to keep in mind:**
- The plan data is Medicare only.
- Drugs given in a doctor's office (Part B, which includes many biologics) are out of scope.
- The survey and the plan data can't be joined person by person (by law), so they meet only at the level of drug classes.
- A real hub has richer signals: benefits-verification results, PA outcomes, specialty-pharmacy shipments and call history. Those would sharpen every number here.

## Seven findings

### 1. A lot of "stopping" is really switching

![What happens after a new start](figures/p3b_outcomes_by_class.png)

Among people who leave their first drug, many simply move to another drug in the same class. That's half of the drop-off in diabetes drugs and more than half in inhalers. **A discontinuation program that doesn't exclude switches will chase patients who are fine.**

### 2. Who stops is only partly predictable, and age matters most

![Main drivers of stopping](figures/p3_shap_global.png)

Younger patients stop more often in every drug class we looked at. So do patients who start with a 30-day rather than a 90-day fill. Higher copays at the start shorten time on therapy, but modestly. A model built on these factors puts about twice the average risk in its top 10%. **That's good enough to decide who to call first. It isn't good enough to decide anything about one person.**

### 3. Copay support pays off where patients actually pay a lot

![Copay cap by class](figures/p4_copay_cap_by_class.png)

Once the drug's price and the patient's insurance are accounted for, an extra $10 a month in copay has only a small average effect on staying on therapy. The effect is concentrated where many patients face real costs. Capping copays at $10 a month would keep about **40 more of every 1,000 new anticoagulant (blood thinner) patients on therapy**, because 64% of them pay more than that. For most generics, few patients pay that much, so a cap changes little.

### 4. Prior authorization reduces use modestly, and plans add it where use is already rising

![PA event study](figures/p4_pa_event_study.png)

When 10% more of a drug's Medicare enrollees face prior authorization, prescriptions fall by about 2% (1.6% across all drugs, 2.2% leaving out the GLP-1 drugs), mostly because fewer prescribers start it. The estimate is about the same (2.3%) when a drug only counts as restricted if every version of it needs PA. But plans tend to add PA to drugs whose use is already climbing, such as the GLP-1 diabetes and weight drugs in 2024. A simple before-and-after comparison therefore understates the effect.

### 5. Restrictions are rising, and they're about the drug, not the place

![Early warning](figures/p5_early_warning.png)

Comparing 2026 plan rules with 2024 prescribing, about **4.2 million patient-drug pairs will newly face PA or step therapy**, while 1.8 million lose a restriction. The increases are in three areas:
- **Sedatives and other drugs flagged as risky for older adults:** alprazolam goes from 1% to 33% of enrollees facing PA.
- **GLP-1 drugs:** now under PA for nearly everyone.
- **The RSV vaccine.**

Friction barely differs between counties, because national plans use the same formulary everywhere. **Plan the response by drug and plan, not by map.**

### 6. Sending field staff where friction is, not where volume is, reaches more patients who need help

![FRM deployment](figures/p5_frm_optimizer.png)

We compared two ways of assigning field reimbursement managers (FRMs) to prescribers under the same capacity: the usual "highest-volume prescribers first", and a plan that favors prescribers whose patients actually face PA or step therapy. With 100 FRMs, the friction-aware plan reaches **13% more patients facing a barrier** (808,000 vs 716,000). With 25–50 FRMs the gain is 22–32%. It does this while visiting prescribers with about 16% fewer specialty patients in total, because it skips high-volume prescribers whose drugs have no barriers to solve.

### 7. One risk cut-off can leave older patients behind

![Who an outreach list reaches](figures/p6_fairness_tpr.png)

The risk model works about equally well for every group we checked (by insurance, income, race and ethnicity, region and sex). But because younger patients really are at higher risk, a list built from "the top 20% by risk" catches 71% of 18–44-year-olds who will stop and only 14% of those over 65. In a Medicare-heavy program, that's most of the patients. **Setting capacity by age group fixes this at almost no cost:** 30% instead of 32% of all at-risk patients caught, with every age group reached about equally. We also found that the model's predictions drifted low in the latest survey wave, so it would need recalibrating before use.

## What a hub or field team would do differently

1. **Separate switchers from true stoppers** before launching discontinuation outreach.
2. **Call first by risk, but set capacity by age group (or payer)** so older patients aren't crowded out. Re-check calibration every quarter.
3. **Target copay support by what patients actually pay,** not by drug class alone. Anticoagulants are the clearest case.
4. **Watch next year's formularies as soon as they're published** (each October). Brief patients and offices on drugs that are newly restricted before January.
5. **Deploy field reimbursement managers by friction × volume, not volume alone.** The same team reaches 13–32% more patients facing barriers.
6. **Treat PA as an access problem at the prescriber's office.** The PA effect runs mostly through fewer prescribers starting a drug, which is where field teams work.

## What would change with real program data

- **Hub and specialty-pharmacy data** (referral, benefits-verification, PA submission and approval dates, shipments) would give exact time to therapy and true persistence. The models would likely become much more accurate than survey data allows.
- **PA approval and denial rates and turnaround times** would show which restrictions actually block patients, not just which exist on paper.
- **Commercial and Medicaid formularies** would extend the friction score beyond Medicare.
- **Physician-administered (Part B) drugs** would bring many specialty biologics into scope.
- **Copay-program data**, including accumulator and maximizer exposure, would show where assistance runs out.

---

Detailed reports: [model results](MODEL_RESULTS.md) · [drug-class profiles](CLASS_PROFILES.md) · [causal estimates](CAUSAL_RESULTS.md) · [prioritization](PRIORITIZATION.md) · [monitoring](MONITORING.md) · [model card](MODEL_CARD.md) · [governance](GOVERNANCE.md) · [glossary](DOMAIN_PRIMER.md)
