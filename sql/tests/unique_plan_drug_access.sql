SELECT release_quarter, formulary_id, ingredient_key, COUNT(*) AS n FROM plan_drug_access
GROUP BY release_quarter, formulary_id, ingredient_key HAVING COUNT(*) > 1
