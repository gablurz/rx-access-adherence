-- One row per MEPS person x panel (2-year longitudinal file) with baseline (round 1 / year 1)
-- characteristics, 2-year weight, pooled variance strata (HC-036), and follow-up.
-- Months are counted as year*12 + month - 1 so differences are in months. Never exported.
WITH lr AS (
  SELECT l.*,
    CASE WHEN inscop5 = 1 THEN 5 WHEN inscop4 = 1 THEN 4 WHEN inscop3 = 1 THEN 3
         WHEN inscop2 = 1 THEN 2 WHEN inscop1 = 1 THEN 1 ELSE 0 END AS last_inscope_round
  FROM src_long l
)
SELECT
  lr.panel, lr.dupersid, lr.longwt, lr.varstr, lr.varpsu, po.stra9624, po.psu9624,
  1995 + lr.panel AS panel_start_year,
  CASE WHEN lr.all5rds = 1 THEN 1 ELSE 0 END AS all5rds,
  CASE WHEN lr.died = 1 THEN 1 ELSE 0 END AS died,
  CASE WHEN lr.inst = 1 THEN 1 ELSE 0 END AS institutionalized,
  CASE WHEN lr.inscop1 = 1 THEN 1 ELSE 0 END AS inscope_round1,
  lr.last_inscope_round,
  CASE WHEN lr.age1 >= 0 THEN lr.age1 END AS age_baseline,
  CASE WHEN lr.sex > 0 THEN lr.sex END AS sex,
  CASE WHEN lr.racethx > 0 THEN lr.racethx END AS racethx,
  CASE WHEN lr.region1 > 0 THEN lr.region1 END AS region_baseline,
  CASE WHEN lr.povcat_y1 > 0 THEN lr.povcat_y1 END AS povcat_baseline,
  CASE WHEN lr.inscov_y1 > 0 THEN lr.inscov_y1 END AS inscov_baseline,
  CASE WHEN lr.mcare_y1 = 1 THEN 1 WHEN lr.mcare_y1 = 2 THEN 0 END AS medicare_baseline,
  CASE WHEN lr.mcaid_y1 = 1 THEN 1 WHEN lr.mcaid_y1 = 2 THEN 0 END AS medicaid_baseline,
  CASE WHEN lr.rthlth1 > 0 THEN lr.rthlth1 END AS health_baseline
FROM lr
LEFT JOIN src_pooled po ON po.dupersid = lr.dupersid AND po.panel = lr.panel
