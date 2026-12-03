-- MEPS person x ingredient x calendar year: adherence proxy (L2) and cost burden (L3).
-- PLAN.md section 5. Person-level: stays in data/, never exported.
--   dsr = min(1, days supplied / days at risk). Days at risk run from the reported start month
--   when the person started the drug that year, else from January 1 (an approximation: MEPS
--   gives no fill dates, so this is an MPR-style proxy, biased upward, not true PDC).
--   low_adherence needs >= 2 fills and no missing days supplied.
--   high_oop_share = person paid >= 50% of the ingredient's total cost that year (decision D3).
WITH py AS (
  SELECT data_year, dupersid, ingredient_key,
         COUNT(*) AS n_fills,
         SUM(days_supply) AS days_supplied,
         SUM(CASE WHEN days_supply IS NULL THEN 1 ELSE 0 END) AS n_missing_days,
         MAX(days_imputed) AS any_days_imputed,
         MAX(CASE WHEN impflag IN (3, 4) THEN 1 ELSE 0 END) AS any_ahrq_imputed_payment,
         SUM(oop) AS oop, SUM(total_paid) AS total_paid,
         MAX(CASE WHEN is_branded THEN 1 ELSE 0 END) AS any_branded,
         MAX(CASE WHEN phartp1 = 1 THEN 1 ELSE 0 END) AS any_mail_order,
         MIN(CASE WHEN begin_year = data_year THEN begin_month END) AS start_month_this_year
  FROM meps_purchase
  WHERE ingredient_key IS NOT NULL
  GROUP BY data_year, dupersid, ingredient_key
),
r AS (
  SELECT py.*,
         CASE WHEN start_month_this_year IS NOT NULL
              THEN 365 - CAST((start_month_this_year - 1) * 30.42 AS INTEGER)
              ELSE 365 END AS days_at_risk
  FROM py
)
SELECT
  r.data_year, r.dupersid, r.ingredient_key, c.ingredient_name,
  c.multum_l1, c.multum_l1_name, c.multum_l2, c.multum_l2_name, c.multum_l3, c.multum_l3_name,
  c.atc4, c.route_group, c.is_chronic,
  r.n_fills, r.days_supplied, r.n_missing_days, r.any_days_imputed, r.any_ahrq_imputed_payment,
  r.days_at_risk, r.start_month_this_year,
  CASE WHEN r.n_missing_days = 0
       THEN LEAST(1.0, CAST(r.days_supplied AS DOUBLE) / r.days_at_risk) END AS dsr,
  CASE WHEN r.n_fills >= 2 AND r.n_missing_days = 0
       THEN CASE WHEN CAST(r.days_supplied AS DOUBLE) / r.days_at_risk < 0.8 THEN 1 ELSE 0 END
       END AS low_adherence,
  r.oop, r.total_paid,
  r.oop / NULLIF(r.total_paid, 0) AS oop_share,
  CASE WHEN r.total_paid > 0
       THEN CASE WHEN r.oop / r.total_paid >= 0.5 THEN 1 ELSE 0 END END AS high_oop_share,
  r.oop * 30.0 / NULLIF(r.days_supplied, 0) AS oop_per_30d,
  r.any_branded, r.any_mail_order,
  y.panel, y.age, y.age_group, y.sex, y.racethx, y.region, y.povcat, y.inscov, y.medicare,
  y.medicaid, y.self_rated_health, y.n_conditions, y.inscope, y.perwt, y.varstr, y.varpsu
FROM r
JOIN meps_person_year y ON y.data_year = r.data_year AND y.dupersid = r.dupersid
LEFT JOIN ingredient_class c ON c.ingredient_key = r.ingredient_key
