-- National Part D drug cost per 30-day fill by ingredient and year (Prescribers by Geography
-- and Drug, national rows). Used to turn coinsurance into an estimated dollar cost share.
SELECT
  CAST(g.data_year AS INTEGER) AS data_year, n.ingredient_key,
  SUM(TRY_CAST(g.Tot_Drug_Cst AS DOUBLE)) AS total_cost,
  SUM(TRY_CAST(g.Tot_30day_Fills AS DOUBLE)) AS fills_30d,
  SUM(TRY_CAST(g.Tot_Clms AS DOUBLE)) AS claims,
  SUM(TRY_CAST(g.Tot_Drug_Cst AS DOUBLE)) / NULLIF(SUM(TRY_CAST(g.Tot_30day_Fills AS DOUBLE)), 0)
    AS cost_per_30d
FROM src_geo_drug g
JOIN ref_name_ingredient n ON n.source = 'partd_geo' AND n.raw_name = g.Gnrc_Name
WHERE g.Prscrbr_Geo_Lvl = 'National' AND n.ingredient_key IS NOT NULL
GROUP BY CAST(g.data_year AS INTEGER), n.ingredient_key
