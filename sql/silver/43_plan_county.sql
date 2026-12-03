-- Plan service area by county (FIPS) and quarter. MA plans list SSA county codes directly;
-- stand-alone PDPs are offered region-wide, so they are expanded to every county in their PDP
-- region using the geographic locator file for the same quarter.
WITH ma AS (
  SELECT DISTINCT release_quarter, CONTRACT_ID AS contract_id, PLAN_ID AS plan_id,
         SEGMENT_ID AS segment_id, TRIM(COUNTY_CODE) AS ssa_county
  FROM src_plan_info
  WHERE NULLIF(TRIM(COUNTY_CODE), '') IS NOT NULL
),
pdp AS (
  SELECT DISTINCT q.release_quarter, q.contract_id, q.plan_id, q.segment_id,
         TRIM(g.COUNTY_CODE) AS ssa_county
  FROM plan_quarter q
  JOIN src_geo_locator g
    ON g.release_quarter = q.release_quarter AND TRIM(g.PDP_REGION_CODE) = q.pdp_region_code
  WHERE q.plan_type = 'PDP'
),
u AS (SELECT * FROM ma UNION SELECT * FROM pdp)
SELECT u.release_quarter, u.contract_id, u.plan_id, u.segment_id, u.ssa_county, x.fips
FROM u LEFT JOIN ssa_fips x ON x.ssa_county = u.ssa_county
