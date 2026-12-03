-- Formulary rows whose RxCUI resolves to an ingredient (target >= 95%).
SELECT share_mapped FROM (
  SELECT AVG(CASE WHEN ingredient_key IS NOT NULL THEN 1.0 ELSE 0.0 END) AS share_mapped
  FROM formulary_drug
) t WHERE share_mapped < 0.95
