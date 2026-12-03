-- County (FIPS) area context: CDC/ATSDR SVI 2022 percentile ranks plus HRSA primary-care
-- shortage designations in force (status Designated or Proposed For Withdrawal, which stay
-- designated until withdrawn): geographic and population HPSAs; whole_county = the HPSA
-- covers the entire county rather than tracts or subdivisions.
WITH hpsa AS (
  SELECT LPAD(state_and_county_federal_information_processing_standard_code, 5, '0') AS fips,
         COUNT(DISTINCT hpsa_id) AS n_hpsa,
         MAX(TRY_CAST(hpsa_score AS DOUBLE)) AS max_hpsa_score,
         MAX(CASE WHEN designation_type LIKE '%Geographic HPSA' THEN 1 ELSE 0 END)
           AS geographic_hpsa,
         MAX(CASE WHEN hpsa_component_type_description = 'Single County' THEN 1 ELSE 0 END)
           AS whole_county_hpsa
  FROM src_hpsa
  WHERE hpsa_status IN ('Designated', 'Proposed For Withdrawal')
    AND designation_type IN ('Geographic HPSA', 'High Needs Geographic HPSA',
                             'HPSA Population')
  GROUP BY LPAD(state_and_county_federal_information_processing_standard_code, 5, '0')
)
SELECT
  s.FIPS AS fips, s.ST_ABBR AS state, s.COUNTY AS county_name,
  TRY_CAST(s.E_TOTPOP AS DOUBLE) AS population,
  TRY_CAST(s.EP_AGE65 AS DOUBLE) AS pct_age65,
  TRY_CAST(s.EP_POV150 AS DOUBLE) AS pct_below_150_poverty,
  TRY_CAST(s.EP_UNINSUR AS DOUBLE) AS pct_uninsured,
  TRY_CAST(s.EP_NOVEH AS DOUBLE) AS pct_no_vehicle,
  NULLIF(TRY_CAST(s.RPL_THEMES AS DOUBLE), -999) AS svi_overall,
  NULLIF(TRY_CAST(s.RPL_THEME1 AS DOUBLE), -999) AS svi_socioeconomic,
  NULLIF(TRY_CAST(s.RPL_THEME2 AS DOUBLE), -999) AS svi_household,
  NULLIF(TRY_CAST(s.RPL_THEME3 AS DOUBLE), -999) AS svi_minority_language,
  NULLIF(TRY_CAST(s.RPL_THEME4 AS DOUBLE), -999) AS svi_housing_transport,
  COALESCE(h.n_hpsa, 0) AS n_primary_care_hpsa,
  h.max_hpsa_score,
  COALESCE(h.geographic_hpsa, 0) AS geographic_hpsa,
  COALESCE(h.whole_county_hpsa, 0) AS whole_county_hpsa
FROM src_svi s
LEFT JOIN hpsa h ON h.fips = s.FIPS
