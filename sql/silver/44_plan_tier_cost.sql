-- Plan cost sharing per tier for a 30-day retail fill in the initial coverage phase
-- (COVERAGE_LEVEL 1, DAYS_SUPPLY 1). cost_type: 1 = copay ($), 2 = coinsurance (fraction).
SELECT
  release_quarter, CONTRACT_ID AS contract_id, PLAN_ID AS plan_id, SEGMENT_ID AS segment_id,
  TRY_CAST(TIER AS INTEGER) AS tier,
  TRY_CAST(COST_TYPE_PREF AS INTEGER) AS cost_type_pref,
  TRY_CAST(COST_AMT_PREF AS DOUBLE) AS cost_amt_pref,
  TRY_CAST(COST_TYPE_NONPREF AS INTEGER) AS cost_type_nonpref,
  TRY_CAST(COST_AMT_NONPREF AS DOUBLE) AS cost_amt_nonpref,
  CASE WHEN TIER_SPECIALTY_YN = 'Y' THEN 1 ELSE 0 END AS specialty_tier,
  CASE WHEN DED_APPLIES_YN = 'Y' THEN 1 ELSE 0 END AS deductible_applies
FROM src_bene_cost
WHERE COVERAGE_LEVEL = '1' AND DAYS_SUPPLY = '1'
