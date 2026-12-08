-- Continuing-user adherence: ratio in [0, 1], ~2-year window (panel 24 runs ~25-27 months:
-- its rounds were stretched during COVID), >= 3 fills.
SELECT panel, dupersid, ingredient_key, dsr, days_at_risk, n_fills
FROM person_drug_adherence
WHERE dsr < 0 OR dsr > 1 OR low_adherence NOT IN (0, 1)
   OR days_at_risk < 700 OR days_at_risk > 900 OR n_fills < 3
