SELECT release_quarter, formulary_id, ingredient_key, tier_min, pa_all, pa_any
FROM plan_drug_access
WHERE tier_min NOT BETWEEN 1 AND 7 OR tier_min > tier_max
   OR pa_all > pa_any OR st_all > st_any OR ql_all > ql_any
   OR est_oop_30d < 0
