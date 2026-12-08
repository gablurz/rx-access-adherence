-- Transpiled from sql/gold/22_plan_drug_access.sql (DuckDB -> Snowflake) by sqlglot.
-- Needs the silver tables it reads; 04_load.sql loads gold only, so this
-- is the in-warehouse rebuild path once silver is staged too.
CREATE OR REPLACE TABLE GOLD.PLAN_DRUG_ACCESS AS
/* Part D formulary x ingredient x release quarter: coverage restrictions and estimated */
/* patient cost for a 30-day retail fill. Track B; no persons. */
/*   pa_all / st_all = every listed version of the ingredient needs PA / step therapy, so a */
/*   patient cannot avoid it; pa_any = at least one version does. */
/*   est_oop_30d mixes plans on this formulary: median copay for plans that use a copay on the */
/*   ingredient's lowest tier, and median coinsurance x national Part D cost per 30-day fill */
/*   for plans that use coinsurance (cost year = contract year, capped at the latest available). */
WITH fd AS (
  SELECT
    release_quarter,
    MAX(contract_year) AS contract_year,
    formulary_id,
    ingredient_key,
    COUNT(DISTINCT rxcui) AS n_rxcui,
    MIN(tier) AS tier_min,
    MAX(tier) AS tier_max,
    MAX(pa) AS pa_any,
    MIN(pa) AS pa_all,
    MAX(st) AS st_any,
    MIN(st) AS st_all,
    MAX(ql) AS ql_any,
    MIN(ql) AS ql_all
  FROM formulary_drug
  WHERE
    NOT ingredient_key IS NULL
  GROUP BY
    release_quarter,
    formulary_id,
    ingredient_key
), tc AS (
  SELECT
    q.release_quarter,
    q.formulary_id,
    t.tier,
    COUNT(*) AS n_plans_tier,
    AVG(
      CASE
        WHEN t.cost_type_pref = 2 OR (
          t.cost_type_pref = 0 AND t.cost_type_nonpref = 2
        )
        THEN 1.0
        ELSE 0.0
      END
    ) AS share_coinsurance,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY
      CASE
        WHEN t.cost_type_pref = 1
        THEN t.cost_amt_pref
        WHEN t.cost_type_pref = 0 AND t.cost_type_nonpref = 1
        THEN t.cost_amt_nonpref
      END) AS median_copay,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY
      CASE
        WHEN t.cost_type_pref = 2
        THEN t.cost_amt_pref
        WHEN t.cost_type_pref = 0 AND t.cost_type_nonpref = 2
        THEN t.cost_amt_nonpref
      END) AS median_coinsurance,
    AVG(CAST(t.specialty_tier AS DOUBLE)) AS share_specialty_tier,
    AVG(CAST(t.deductible_applies AS DOUBLE)) AS share_deductible_applies
  FROM plan_quarter AS q
  JOIN plan_tier_cost AS t
    ON t.release_quarter = q.release_quarter
    AND t.contract_id = q.contract_id
    AND t.plan_id = q.plan_id
    AND t.segment_id = q.segment_id
  GROUP BY
    q.release_quarter,
    q.formulary_id,
    t.tier
), maxyr AS (
  SELECT
    MAX(data_year) AS y
  FROM ingredient_cost_30d
)
SELECT
  fd.release_quarter,
  fd.contract_year,
  fd.formulary_id,
  fd.ingredient_key,
  c.ingredient_name,
  c.multum_l1,
  c.multum_l1_name,
  c.multum_l2,
  c.multum_l2_name,
  c.multum_l3,
  c.multum_l3_name,
  c.atc4,
  c.route_group,
  c.is_chronic,
  fd.n_rxcui,
  fd.tier_min,
  fd.tier_max,
  fd.pa_any,
  fd.pa_all,
  fd.st_any,
  fd.st_all,
  fd.ql_any,
  fd.ql_all,
  fq.n_plans,
  fq.n_pdp_plans,
  fq.n_mapd_plans,
  fq.enrollment,
  fq.avg_network_pharmacies,
  tc.share_specialty_tier,
  tc.share_coinsurance,
  tc.median_copay,
  tc.median_coinsurance,
  tc.share_deductible_applies,
  ic.cost_per_30d AS drug_cost_per_30d,
  COALESCE((
    1 - tc.share_coinsurance
  ) * tc.median_copay, 0) + COALESCE(tc.share_coinsurance * tc.median_coinsurance * ic.cost_per_30d, 0) AS est_oop_30d
FROM fd
CROSS JOIN maxyr
LEFT JOIN formulary_quarter AS fq
  ON fq.release_quarter = fd.release_quarter AND fq.formulary_id = fd.formulary_id
LEFT JOIN tc
  ON tc.release_quarter = fd.release_quarter
  AND tc.formulary_id = fd.formulary_id
  AND tc.tier = fd.tier_min
LEFT JOIN ingredient_cost_30d AS ic
  ON ic.ingredient_key = fd.ingredient_key
  AND ic.data_year = CASE WHEN fd.contract_year > maxyr.y THEN maxyr.y ELSE fd.contract_year END
LEFT JOIN ingredient_class AS c
  ON c.ingredient_key = fd.ingredient_key;
