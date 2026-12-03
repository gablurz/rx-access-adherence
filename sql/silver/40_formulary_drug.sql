-- Part D formulary x RxCUI x SPUF release quarter, typed, with ingredient key.
-- contract_year is the plan year the file describes (Q4 releases already describe next year).
SELECT
  f.release_quarter,
  TRY_CAST(f.CONTRACT_YEAR AS INTEGER) AS contract_year,
  f.FORMULARY_ID AS formulary_id,
  TRY_CAST(f.FORMULARY_VERSION AS INTEGER) AS formulary_version,
  TRIM(f.RXCUI) AS rxcui,
  f.NDC AS ndc11,
  c.ingredient_key,
  TRY_CAST(f.TIER_LEVEL_VALUE AS INTEGER) AS tier,
  CASE WHEN f.PRIOR_AUTHORIZATION_YN = 'Y' THEN 1 ELSE 0 END AS pa,
  CASE WHEN f.STEP_THERAPY_YN = 'Y' THEN 1 ELSE 0 END AS st,
  CASE WHEN f.QUANTITY_LIMIT_YN = 'Y' THEN 1 ELSE 0 END AS ql,
  TRY_CAST(f.QUANTITY_LIMIT_AMOUNT AS DOUBLE) AS ql_amount,
  TRY_CAST(f.QUANTITY_LIMIT_DAYS AS INTEGER) AS ql_days
FROM src_formulary f
LEFT JOIN ref_rxcui_concept c ON c.rxcui = TRIM(f.RXCUI)
