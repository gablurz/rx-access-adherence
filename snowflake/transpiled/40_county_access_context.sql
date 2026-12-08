-- Transpiled from sql/gold/40_county_access_context.sql (DuckDB -> Snowflake) by sqlglot.
-- Needs the silver tables it reads; 04_load.sql loads gold only, so this
-- is the in-warehouse rebuild path once silver is staged too.
CREATE OR REPLACE TABLE GOLD.COUNTY_ACCESS_CONTEXT AS
/* County (FIPS) x release quarter: Part D plan supply, enrollment, network breadth and area */
/* context (SVI 2022, primary-care HPSA). Track B; never joined to MEPS persons (PLAN.md s.3). */
WITH quarters AS (
  SELECT DISTINCT
    release_quarter
  FROM plan_quarter
), plans AS (
  SELECT
    pc.release_quarter,
    pc.fips,
    COUNT(*) AS n_plans,
    SUM(CASE WHEN q.plan_type = 'PDP' THEN 1 ELSE 0 END) AS n_pdp_plans,
    SUM(CASE WHEN q.plan_type = 'MA-PD' THEN 1 ELSE 0 END) AS n_mapd_plans,
    COUNT(DISTINCT q.formulary_id) AS n_formularies,
    COUNT(DISTINCT pc.contract_id) AS n_contracts,
    MIN(CASE WHEN q.plan_type = 'PDP' THEN q.premium END) AS min_pdp_premium,
    AVG(n.n_pharmacies) AS avg_network_pharmacies
  FROM plan_county AS pc
  JOIN plan_quarter AS q
    ON q.release_quarter = pc.release_quarter
    AND q.contract_id = pc.contract_id
    AND q.plan_id = pc.plan_id
    AND q.segment_id = pc.segment_id
  LEFT JOIN plan_network AS n
    ON n.release_quarter = pc.release_quarter
    AND n.contract_id = pc.contract_id
    AND n.plan_id = pc.plan_id
    AND n.segment_id = pc.segment_id
  WHERE
    NOT pc.fips IS NULL
  GROUP BY
    pc.release_quarter,
    pc.fips
), enr AS (
  SELECT
    release_quarter,
    fips,
    SUM(enrollment) AS partd_enrollment,
    SUM(suppressed) AS n_suppressed_cells
  FROM cpsc_enrollment
  WHERE
    NOT fips IS NULL
  GROUP BY
    release_quarter,
    fips
)
SELECT
  a.fips,
  qu.release_quarter,
  a.state,
  a.county_name,
  a.population,
  a.pct_age65,
  a.pct_below_150_poverty,
  a.pct_uninsured,
  a.pct_no_vehicle,
  a.svi_overall,
  a.svi_socioeconomic,
  a.svi_household,
  a.svi_minority_language,
  a.svi_housing_transport,
  a.n_primary_care_hpsa,
  a.max_hpsa_score,
  a.geographic_hpsa,
  a.whole_county_hpsa,
  COALESCE(p.n_plans, 0) AS n_plans,
  COALESCE(p.n_pdp_plans, 0) AS n_pdp_plans,
  COALESCE(p.n_mapd_plans, 0) AS n_mapd_plans,
  COALESCE(p.n_formularies, 0) AS n_formularies,
  COALESCE(p.n_contracts, 0) AS n_contracts,
  p.min_pdp_premium,
  p.avg_network_pharmacies,
  e.partd_enrollment,
  e.n_suppressed_cells,
  e.partd_enrollment / NULLIF(a.population * a.pct_age65 / 100.0, 0) AS partd_enrollment_per_65plus
FROM county_area AS a
CROSS JOIN quarters AS qu
LEFT JOIN plans AS p
  ON p.fips = a.fips AND p.release_quarter = qu.release_quarter
LEFT JOIN enr AS e
  ON e.fips = a.fips AND e.release_quarter = qu.release_quarter;
