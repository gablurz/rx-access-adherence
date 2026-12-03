SELECT panel, dupersid, ingredient_key, COUNT(*) AS n FROM person_drug_episodes
GROUP BY panel, dupersid, ingredient_key HAVING COUNT(*) > 1
