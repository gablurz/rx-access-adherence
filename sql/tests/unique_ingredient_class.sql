SELECT ingredient_key, COUNT(*) AS n FROM ingredient_class
GROUP BY ingredient_key HAVING COUNT(*) > 1
