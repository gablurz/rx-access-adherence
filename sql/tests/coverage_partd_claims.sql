-- PLAN.md section 4 target: >= 95% of Part D claims (Tot_Clms) mapped to ingredient and class.
SELECT share_ingredient, share_class FROM (
  SELECT SUM(CASE WHEN d.ingredient_key IS NOT NULL THEN d.claims ELSE 0 END) / SUM(d.claims)
           AS share_ingredient,
         SUM(CASE WHEN c.multum_l2 IS NOT NULL THEN d.claims ELSE 0 END) / SUM(d.claims)
           AS share_class
  FROM prescriber_drug d LEFT JOIN ingredient_class c ON c.ingredient_key = d.ingredient_key
) t WHERE share_ingredient < 0.95 OR share_class < 0.95
