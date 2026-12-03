SELECT data_year, dupersid, ingredient_key, COUNT(*) AS n FROM person_drug_years
GROUP BY data_year, dupersid, ingredient_key HAVING COUNT(*) > 1
