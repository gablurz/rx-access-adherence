-- PLAN.md section 4 target: >= 95% of MEPS drug purchases mapped to an ingredient and class.
-- Denominator = identifiable drug records: supplies (no Multum class) and records whose drug
-- AHRQ masks for confidentiality (NDC withheld, name replaced by class name) are excluded;
-- MAPPING_COVERAGE.md reports the raw rate too.
SELECT share_ingredient, share_class FROM (
  SELECT AVG(CASE WHEN m.ingredient_key IS NOT NULL THEN 1.0 ELSE 0.0 END) AS share_ingredient,
         AVG(CASE WHEN c.multum_l2 IS NOT NULL THEN 1.0 ELSE 0.0 END) AS share_class
  FROM meps_purchase m LEFT JOIN ingredient_class c ON c.ingredient_key = m.ingredient_key
  WHERE m.record_type IN ('drug', 'unmapped')
) t WHERE share_ingredient < 0.95 OR share_class < 0.95
