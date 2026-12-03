-- Part D prescriber (NPI) x ingredient x year. Several brand/generic rows of one ingredient
-- are summed; benes is summed across those rows, so it is an upper bound (a beneficiary on
-- two brands of one ingredient counts twice). CMS suppresses cells under 11 at source.
SELECT
  CAST(d.data_year AS INTEGER) AS data_year, d.Prscrbr_NPI AS npi, n.ingredient_key,
  COUNT(*) AS n_source_rows,
  SUM(TRY_CAST(d.Tot_Clms AS DOUBLE)) AS claims,
  SUM(TRY_CAST(d.Tot_30day_Fills AS DOUBLE)) AS fills_30d,
  SUM(TRY_CAST(d.Tot_Day_Suply AS DOUBLE)) AS days_supply,
  SUM(TRY_CAST(d.Tot_Drug_Cst AS DOUBLE)) AS drug_cost,
  SUM(TRY_CAST(d.Tot_Benes AS DOUBLE)) AS benes_upper,
  SUM(TRY_CAST(d.GE65_Tot_Clms AS DOUBLE)) AS claims_65plus,
  SUM(CASE WHEN UPPER(d.Brnd_Name) <> UPPER(d.Gnrc_Name)
           THEN TRY_CAST(d.Tot_Clms AS DOUBLE) ELSE 0 END) AS claims_brand_name
FROM src_prescriber_drug d
LEFT JOIN ref_name_ingredient n ON n.source = 'partd_prescriber' AND n.raw_name = d.Gnrc_Name
GROUP BY CAST(d.data_year AS INTEGER), d.Prscrbr_NPI, n.ingredient_key
