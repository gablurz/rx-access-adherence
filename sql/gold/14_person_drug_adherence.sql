-- MEPS person x ingredient x panel: adherence among CONTINUING users (L2, primary). PLAN.md section 5.
-- Person-level: stays in data/, never exported.
-- Why not the calendar-year DSR (person_drug_years.dsr)? Without fill dates, a person who starts or
-- stops mid-year gets a low annual ratio, so the annual measure mixes non-persistence with
-- under-filling (52% "low"). Here the population is people on the drug for the whole panel:
--   in scope all 5 rounds, chronic ingredient, a purchase in round 1 AND in round 5, >= 3 fills,
--   no missing days supplied (after imputation).
-- Window = round 1 start to round 5 end (~24 months), so 90-day-fill timing at the edges averages
-- out over two years.  dsr = min(1, days supplied / days in window); low_adherence = dsr < 0.8.
WITH pp AS (
  SELECT m.*
  FROM meps_purchase m
  JOIN meps_person_panel p ON p.dupersid = m.dupersid AND p.panel = m.panel
  WHERE m.ingredient_key IS NOT NULL
    AND m.purchrd BETWEEN 1 AND 5
    AND m.data_year BETWEEN p.panel_start_year AND p.panel_start_year + 1
    AND p.last_inscope_round = 5
),
a AS (
  SELECT panel, dupersid, ingredient_key,
         COUNT(*) AS n_fills,
         MIN(purchrd) AS first_round, MAX(purchrd) AS last_round,
         SUM(days_supply) AS days_supplied,
         SUM(CASE WHEN days_supply IS NULL THEN 1 ELSE 0 END) AS n_missing_days,
         MAX(days_imputed) AS any_days_imputed,
         MAX(CASE WHEN impflag IN (3, 4) THEN 1 ELSE 0 END) AS any_ahrq_imputed_payment,
         SUM(oop) AS oop, SUM(total_paid) AS total_paid,
         MAX(CASE WHEN is_branded THEN 1 ELSE 0 END) AS any_branded,
         MAX(CASE WHEN phartp1 = 1 THEN 1 ELSE 0 END) AS any_mail_order,
         MAX(CASE WHEN medicare_paid > 0 THEN 1 ELSE 0 END) AS any_medicare_paid,
         MAX(CASE WHEN medicaid_paid > 0 THEN 1 ELSE 0 END) AS any_medicaid_paid,
         MAX(CASE WHEN private_paid > 0 THEN 1 ELSE 0 END) AS any_private_paid
  FROM pp
  GROUP BY panel, dupersid, ingredient_key
),
w AS (
  SELECT panel, dupersid, MIN(start_month) AS window_start, MAX(end_month) AS window_end
  FROM meps_person_round
  GROUP BY panel, dupersid
),
nchronic AS (  -- other chronic ingredients the person filled in the panel (polypharmacy)
  SELECT a.panel, a.dupersid, COUNT(*) AS n_chronic_ingredients
  FROM a JOIN ingredient_class c ON c.ingredient_key = a.ingredient_key
  WHERE c.is_chronic = 1
  GROUP BY a.panel, a.dupersid
),
d AS (
  SELECT a.*, w.window_start, w.window_end,
         CAST((w.window_end - w.window_start + 1) * 30.42 AS INTEGER) AS days_at_risk
  FROM a JOIN w ON w.panel = a.panel AND w.dupersid = a.dupersid
  WHERE a.first_round = 1 AND a.last_round = 5 AND a.n_fills >= 3 AND a.n_missing_days = 0
    AND w.window_end > w.window_start
)
SELECT
  d.panel, d.dupersid, d.ingredient_key, c.ingredient_name,
  c.multum_l1, c.multum_l1_name, c.multum_l2, c.multum_l2_name, c.multum_l3, c.multum_l3_name,
  c.atc4, c.route_group,
  d.n_fills, d.days_supplied, d.days_at_risk, d.any_days_imputed, d.any_ahrq_imputed_payment,
  LEAST(1.0, CAST(d.days_supplied AS DOUBLE) / d.days_at_risk) AS dsr,
  CASE WHEN CAST(d.days_supplied AS DOUBLE) / d.days_at_risk < 0.8 THEN 1 ELSE 0 END
    AS low_adherence,
  d.oop, d.total_paid, d.oop / NULLIF(d.total_paid, 0) AS oop_share,
  d.oop * 30.0 / NULLIF(d.days_supplied, 0) AS oop_per_30d,
  d.total_paid * 30.0 / NULLIF(d.days_supplied, 0) AS cost_per_30d,
  d.any_branded, d.any_mail_order, d.any_medicare_paid, d.any_medicaid_paid, d.any_private_paid,
  n.n_chronic_ingredients,
  pp.panel_start_year, pp.age_baseline, pp.sex, pp.racethx, pp.region_baseline,
  pp.povcat_baseline, pp.inscov_baseline, pp.medicare_baseline, pp.medicaid_baseline,
  pp.health_baseline, pp.longwt, pp.varstr, pp.varpsu, pp.stra9624, pp.psu9624
FROM d
JOIN ingredient_class c ON c.ingredient_key = d.ingredient_key AND c.is_chronic = 1
JOIN meps_person_panel pp ON pp.dupersid = d.dupersid AND pp.panel = d.panel
LEFT JOIN nchronic n ON n.panel = d.panel AND n.dupersid = d.dupersid
