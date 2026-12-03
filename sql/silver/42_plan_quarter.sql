-- One row per Part D plan (contract x plan x segment) x SPUF release quarter.
-- plan_type from the contract prefix: S = stand-alone PDP, H/R = Medicare Advantage (MA-PD),
-- E = employer/union-only.
SELECT
  release_quarter, CONTRACT_ID AS contract_id, PLAN_ID AS plan_id, SEGMENT_ID AS segment_id,
  MAX(FORMULARY_ID) AS formulary_id,
  CASE SUBSTRING(CONTRACT_ID, 1, 1) WHEN 'S' THEN 'PDP' WHEN 'H' THEN 'MA-PD'
       WHEN 'R' THEN 'MA-PD' WHEN 'E' THEN 'Employer' ELSE 'Other' END AS plan_type,
  MAX(TRY_CAST(PREMIUM AS DOUBLE)) AS premium,
  MAX(TRY_CAST(DEDUCTIBLE AS DOUBLE)) AS deductible,
  MAX(CASE WHEN TRIM(SNP) IN ('1', '2', '3') THEN 1 ELSE 0 END) AS is_snp,
  MAX(NULLIF(TRIM(PDP_REGION_CODE), '')) AS pdp_region_code,
  MAX(NULLIF(TRIM(MA_REGION_CODE), '')) AS ma_region_code,
  MAX(CASE WHEN PLAN_SUPPRESSED_YN = 'Y' THEN 1 ELSE 0 END) AS plan_suppressed,
  COUNT(DISTINCT NULLIF(TRIM(COUNTY_CODE), '')) AS n_counties_listed
FROM src_plan_info
GROUP BY release_quarter, CONTRACT_ID, PLAN_ID, SEGMENT_ID
