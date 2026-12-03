SELECT data_year, npi, ingredient_key, COUNT(*) AS n FROM prescriber_drug_volume
GROUP BY data_year, npi, ingredient_key HAVING COUNT(*) > 1
