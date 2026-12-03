-- One row per MEPS person x data year (Full-Year Consolidated file), reserved codes -> NULL.
-- INSCOV: 1 any private, 2 public only, 3 uninsured. Person-level; never exported.
WITH cond AS (
  SELECT data_year, dupersid, COUNT(DISTINCT ccsr1) AS n_conditions
  FROM src_cond WHERE ccsr1 IS NOT NULL AND ccsr1 NOT LIKE '-%'
  GROUP BY data_year, dupersid
)
SELECT
  f.data_year, f.dupersid, f.panel, f.perwt, f.varstr, f.varpsu,
  CASE WHEN f.age >= 0 THEN f.age END AS age,
  CASE WHEN f.age < 0 THEN NULL WHEN f.age < 18 THEN '0-17' WHEN f.age < 45 THEN '18-44'
       WHEN f.age < 65 THEN '45-64' ELSE '65+' END AS age_group,
  CASE WHEN f.sex > 0 THEN f.sex END AS sex,
  CASE WHEN f.racethx > 0 THEN f.racethx END AS racethx,
  CASE WHEN f.region > 0 THEN f.region END AS region,
  CASE WHEN f.povcat > 0 THEN f.povcat END AS povcat,
  f.faminc,
  CASE WHEN f.inscov > 0 THEN f.inscov END AS inscov,
  CASE WHEN f.mcare = 1 THEN 1 WHEN f.mcare = 2 THEN 0 END AS medicare,
  CASE WHEN f.mcaid = 1 THEN 1 WHEN f.mcaid = 2 THEN 0 END AS medicaid,
  CASE WHEN f.unins = 1 THEN 1 WHEN f.unins = 2 THEN 0 END AS uninsured_all_year,
  CASE WHEN f.rthlth > 0 THEN f.rthlth END AS self_rated_health,
  CASE WHEN f.mnhlth > 0 THEN f.mnhlth END AS self_rated_mental_health,
  f.inscope, f.rxexp AS rx_total_year, f.rxslf AS rx_oop_year,
  COALESCE(c.n_conditions, 0) AS n_conditions
FROM src_fyc f
LEFT JOIN cond c ON c.data_year = f.data_year AND c.dupersid = f.dupersid
