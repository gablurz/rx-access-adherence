-- CPSC monthly enrollment for Part D plans, mapped to the SPUF release quarter it weights.
-- SPUF Q1-Q3 releases describe the current plan year, so they use that year's Feb/May/Aug
-- files. A Q4 release already describes NEXT year's plans, so it uses the following February
-- (the first month those plans have enrollment). November files are therefore not used.
-- Counts of 10 or fewer are published as '*': kept as NULL with suppressed = 1.
-- CPSC has no segment, so weights are at contract x plan.
WITH e AS (
  SELECT month, SUBSTRING(month, 1, 4) AS yyyy, SUBSTRING(month, 6, 2) AS mm,
         contract_number AS contract_id, LPAD(plan_id, 3, '0') AS plan_id,
         ssa_state_county_code AS ssa_county, LPAD(fips_state_county_code, 5, '0') AS fips,
         TRY_CAST(enrollment AS INTEGER) AS enrollment
  FROM src_cpsc_enrollment
  WHERE plan_id IS NOT NULL
),
m AS (
  SELECT yyyy || CASE mm WHEN '02' THEN 'Q1' WHEN '05' THEN 'Q2' ELSE 'Q3' END
           AS release_quarter, e.*
  FROM e WHERE mm IN ('02', '05', '08')
  UNION ALL
  SELECT CAST(CAST(yyyy AS INTEGER) - 1 AS VARCHAR) || 'Q4' AS release_quarter, e.*
  FROM e WHERE mm = '02'
)
SELECT m.release_quarter, m.month, m.contract_id, m.plan_id, m.ssa_county, m.fips,
       m.enrollment, CASE WHEN m.enrollment IS NULL THEN 1 ELSE 0 END AS suppressed
FROM m
WHERE EXISTS (SELECT 1 FROM plan_quarter q
              WHERE q.release_quarter = m.release_quarter
                AND q.contract_id = m.contract_id AND q.plan_id = m.plan_id)
