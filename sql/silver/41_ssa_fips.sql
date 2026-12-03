-- SSA county code -> FIPS county code, taken from CPSC enrollment files (both codes present).
-- If an SSA code ever maps to more than one FIPS code, the most frequent pairing wins.
WITH pairs AS (
  SELECT ssa_state_county_code AS ssa_county, fips_state_county_code AS fips, COUNT(*) AS n
  FROM src_cpsc_enrollment
  WHERE ssa_state_county_code IS NOT NULL AND fips_state_county_code IS NOT NULL
  GROUP BY ssa_state_county_code, fips_state_county_code
),
ranked AS (
  SELECT ssa_county, fips, n,
         ROW_NUMBER() OVER (PARTITION BY ssa_county ORDER BY n DESC, fips) AS rn
  FROM pairs
)
SELECT ssa_county, LPAD(fips, 5, '0') AS fips FROM ranked WHERE rn = 1
