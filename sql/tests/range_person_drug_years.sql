-- Value ranges for the adherence and cost labels.
SELECT data_year, dupersid, ingredient_key, dsr, oop_share, low_adherence, high_oop_share
FROM person_drug_years
WHERE dsr < 0 OR dsr > 1
   OR oop_share < 0 OR oop_share > 1.001
   OR low_adherence NOT IN (0, 1) OR high_oop_share NOT IN (0, 1)
   OR days_at_risk < 1 OR days_at_risk > 365
