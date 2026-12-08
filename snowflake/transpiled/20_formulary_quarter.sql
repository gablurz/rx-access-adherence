-- Transpiled from sql/gold/20_formulary_quarter.sql (DuckDB -> Snowflake) by sqlglot.
-- Needs the silver tables it reads; 04_load.sql loads gold only, so this
-- is the in-warehouse rebuild path once silver is staged too.
CREATE OR REPLACE TABLE GOLD.FORMULARY_QUARTER AS
/* Part D formulary x release quarter: how many plans use it, their enrollment (CPSC, matching */
/* month) and average pharmacy network size. Denominator for enrollment-weighted metrics */
/* (decision D6). CPSC has no segment, so a contract-plan's enrollment is split evenly across */
/* its segments; enrollment in suppressed county cells (<= 10) is not counted. */
WITH pe AS (
  SELECT
    release_quarter,
    contract_id,
    plan_id,
    SUM(enrollment) AS enrollment,
    SUM(suppressed) AS n_suppressed_cells
  FROM cpsc_enrollment
  GROUP BY
    release_quarter,
    contract_id,
    plan_id
), segs AS (
  SELECT
    release_quarter,
    contract_id,
    plan_id,
    COUNT(*) AS n_segments
  FROM plan_quarter
  GROUP BY
    release_quarter,
    contract_id,
    plan_id
), p AS (
  SELECT
    q.release_quarter,
    q.contract_id,
    q.plan_id,
    q.segment_id,
    q.formulary_id,
    q.plan_type,
    q.premium,
    q.deductible,
    CAST(pe.enrollment AS DOUBLE) / s.n_segments AS enrollment,
    n.n_pharmacies,
    n.n_preferred_retail
  FROM plan_quarter AS q
  JOIN segs AS s
    ON s.release_quarter = q.release_quarter
    AND s.contract_id = q.contract_id
    AND s.plan_id = q.plan_id
  LEFT JOIN pe
    ON pe.release_quarter = q.release_quarter
    AND pe.contract_id = q.contract_id
    AND pe.plan_id = q.plan_id
  LEFT JOIN plan_network AS n
    ON n.release_quarter = q.release_quarter
    AND n.contract_id = q.contract_id
    AND n.plan_id = q.plan_id
    AND n.segment_id = q.segment_id
)
SELECT
  release_quarter,
  formulary_id,
  COUNT(*) AS n_plans,
  SUM(CASE WHEN plan_type = 'PDP' THEN 1 ELSE 0 END) AS n_pdp_plans,
  SUM(CASE WHEN plan_type = 'MA-PD' THEN 1 ELSE 0 END) AS n_mapd_plans,
  SUM(enrollment) AS enrollment,
  SUM(CASE WHEN enrollment IS NULL THEN 1 ELSE 0 END) AS n_plans_no_enrollment,
  AVG(premium) AS avg_premium,
  AVG(deductible) AS avg_deductible,
  AVG(n_pharmacies) AS avg_network_pharmacies,
  AVG(n_preferred_retail) AS avg_preferred_pharmacies
FROM p
GROUP BY
  release_quarter,
  formulary_id;
