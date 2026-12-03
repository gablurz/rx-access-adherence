-- Drug dictionary: one row per ingredient key with Multum class (L1/L2/L3), ATC4, route group
-- and the chronic (maintenance) flag. Contains no person data.
--   * Multum class = the modal class across MEPS purchase records of that ingredient
--     (class_source = 'meps'). Ingredients not identifiable in MEPS (CMS-only, or masked by
--     AHRQ) fall back, in order, to: the class of the combination's component with the most
--     MEPS records ('component'); the modal Multum class of MEPS-classed ingredients sharing
--     one of its ATC level-4 codes ('atc4'), else level 3 ('atc3'), else level 2 ('atc2').
--     All of an ingredient's ATC codes are used (e.g. fluconazole is D01AC and J02AC).
--   * ATC4 = first ATC level-4 code alphabetically for single ingredients (all codes are in
--     ref_ingredient_atc); NULL for combinations.
--   * chronic = reviewed clinical list (seed_chronic_classes, L3 overrides L2) AND empirical
--     rule (median >= 3 fills and >= 90 days supplied per MEPS person-ingredient-year), unless
--     a reviewed per-ingredient decision exists (seed_chronic_ingredient_overrides).
WITH rec AS (
  SELECT ingredient_key, tc1, tc1s1, tc1s1_1, COUNT(*) AS n
  FROM meps_purchase
  WHERE ingredient_key IS NOT NULL AND tc1 IS NOT NULL
  GROUP BY ingredient_key, tc1, tc1s1, tc1s1_1
),
modal AS (
  SELECT ingredient_key, tc1, tc1s1, tc1s1_1, n,
         SUM(n) OVER (PARTITION BY ingredient_key) AS n_total,
         ROW_NUMBER() OVER (PARTITION BY ingredient_key
                            ORDER BY n DESC, tc1, tc1s1, tc1s1_1) AS rn
  FROM rec
),
direct AS (
  SELECT ingredient_key, tc1, tc1s1, tc1s1_1, n_total AS meps_records,
         CAST(n AS DOUBLE) / n_total AS modal_share
  FROM modal WHERE rn = 1
),
component AS (  -- ingredient_key -> each IN component (keys are '+'-joined IN RxCUIs)
  SELECT i.ingredient_key, d.ingredient_key AS comp_key, d.tc1, d.tc1s1, d.tc1s1_1,
         ROW_NUMBER() OVER (PARTITION BY i.ingredient_key
                            ORDER BY d.meps_records DESC, d.ingredient_key) AS rn
  FROM ref_ingredient i
  JOIN direct d
    ON ('+' || i.ingredient_key || '+') LIKE ('%+' || d.ingredient_key || '+%')
  WHERE i.n_ingredients > 1 AND d.ingredient_key NOT LIKE '%+%'
),
atc AS (  -- one display code per single ingredient (first alphabetically)
  SELECT ingredient_rxcui, MIN(atc4) AS atc4 FROM ref_ingredient_atc GROUP BY ingredient_rxcui
),
atc_votes AS (  -- Multum class of MEPS-classed single ingredients, by EVERY ATC4 code they have
  SELECT a.atc4, d.tc1, d.tc1s1, d.tc1s1_1, COUNT(*) AS n
  FROM direct d JOIN ref_ingredient_atc a ON a.ingredient_rxcui = d.ingredient_key
  GROUP BY a.atc4, d.tc1, d.tc1s1, d.tc1s1_1
),
lvl_votes AS (  -- the same votes rolled up to ATC levels 4, 3 and 2
  SELECT 4 AS lvl, atc4 AS code, tc1, tc1s1, tc1s1_1, n FROM atc_votes
  UNION ALL
  SELECT 3, SUBSTRING(atc4, 1, 4), tc1, tc1s1, tc1s1_1, n FROM atc_votes
  UNION ALL
  SELECT 2, SUBSTRING(atc4, 1, 3), tc1, tc1s1, tc1s1_1, n FROM atc_votes
),
lvl_map AS (  -- modal class per ATC code at each level, with its vote count
  SELECT lvl, code, tc1, tc1s1, tc1s1_1, n FROM (
    SELECT lvl, code, tc1, tc1s1, tc1s1_1, SUM(n) AS n,
           ROW_NUMBER() OVER (PARTITION BY lvl, code
                              ORDER BY SUM(n) DESC, tc1, tc1s1, tc1s1_1) AS rn
    FROM lvl_votes GROUP BY lvl, code, tc1, tc1s1, tc1s1_1) t WHERE rn = 1
),
atc_class AS (  -- best class for each ingredient: most specific level, then most votes
  SELECT ingredient_rxcui, lvl, tc1, tc1s1, tc1s1_1 FROM (
    SELECT a.ingredient_rxcui, m.lvl, m.tc1, m.tc1s1, m.tc1s1_1,
           ROW_NUMBER() OVER (PARTITION BY a.ingredient_rxcui
                              ORDER BY m.lvl DESC, m.n DESC, m.code) AS rn
    FROM ref_ingredient_atc a
    JOIN lvl_map m ON (m.lvl = 4 AND m.code = a.atc4)
                   OR (m.lvl = 3 AND m.code = SUBSTRING(a.atc4, 1, 4))
                   OR (m.lvl = 2 AND m.code = SUBSTRING(a.atc4, 1, 3))) t
  WHERE rn = 1
),
cls AS (
  SELECT i.ingredient_key, i.ingredient_name, i.n_ingredients,
         COALESCE(d.tc1, c.tc1, ac.tc1) AS multum_l1,
         COALESCE(d.tc1s1, c.tc1s1, ac.tc1s1) AS multum_l2,
         CASE WHEN d.ingredient_key IS NOT NULL THEN d.tc1s1_1
              WHEN c.ingredient_key IS NOT NULL THEN c.tc1s1_1
              ELSE ac.tc1s1_1 END AS multum_l3,
         CASE WHEN d.ingredient_key IS NOT NULL THEN 'meps'
              WHEN c.ingredient_key IS NOT NULL THEN 'component'
              WHEN ac.lvl IS NOT NULL THEN 'atc' || CAST(ac.lvl AS VARCHAR) END AS class_source,
         COALESCE(d.meps_records, 0) AS meps_records, d.modal_share
  FROM ref_ingredient i
  LEFT JOIN direct d ON d.ingredient_key = i.ingredient_key
  LEFT JOIN component c ON c.ingredient_key = i.ingredient_key AND c.rn = 1
  LEFT JOIN atc_class ac ON ac.ingredient_rxcui = i.ingredient_key
),
route AS (
  SELECT ingredient_key, route_group,
         ROW_NUMBER() OVER (PARTITION BY ingredient_key ORDER BY COUNT(*) DESC, route_group) AS rn
  FROM ref_rxcui_concept
  WHERE ingredient_key IS NOT NULL AND route_group IS NOT NULL
  GROUP BY ingredient_key, route_group
),
pyear AS (
  SELECT ingredient_key, dupersid, data_year, COUNT(*) AS fills, SUM(days_supply) AS days
  FROM meps_purchase WHERE ingredient_key IS NOT NULL
  GROUP BY ingredient_key, dupersid, data_year
),
emp AS (
  SELECT ingredient_key, COUNT(DISTINCT dupersid) AS meps_persons,
         PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY fills) AS median_fills_per_year,
         PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days) AS median_days_per_year
  FROM pyear GROUP BY ingredient_key
),
seed AS (
  SELECT CAST(level AS INTEGER) AS level, CAST(multum_code AS INTEGER) AS code,
         CAST(chronic AS INTEGER) AS chronic
  FROM seed_chronic_classes
),
ovr AS (
  SELECT LOWER(TRIM(ingredient_name)) AS ingredient_name, CAST(chronic AS INTEGER) AS chronic
  FROM seed_chronic_ingredient_overrides
)
SELECT
  c.ingredient_key, c.ingredient_name, c.n_ingredients,
  c.multum_l1, m1.multum_name AS multum_l1_name,
  c.multum_l2, m2.multum_name AS multum_l2_name,
  c.multum_l3, m3.multum_name AS multum_l3_name,
  c.class_source, c.meps_records, c.modal_share,
  a.atc4, an.atc4_name, r.route_group,
  e.meps_persons, e.median_fills_per_year, e.median_days_per_year,
  COALESCE(s3.chronic, s2.chronic, 0) AS chronic_clinical,
  CASE WHEN e.median_fills_per_year >= 3 AND e.median_days_per_year >= 90 THEN 1 ELSE 0 END
    AS chronic_empirical,
  COALESCE(o.chronic,
           CASE WHEN COALESCE(s3.chronic, s2.chronic, 0) = 1
                 AND e.median_fills_per_year >= 3 AND e.median_days_per_year >= 90
                THEN 1 ELSE 0 END) AS is_chronic,
  CASE WHEN o.chronic IS NOT NULL THEN 1 ELSE 0 END AS chronic_reviewed
FROM cls c
LEFT JOIN ref_multum_class m1 ON m1.multum_code = c.multum_l1
LEFT JOIN ref_multum_class m2 ON m2.multum_code = c.multum_l2
LEFT JOIN ref_multum_class m3 ON m3.multum_code = c.multum_l3
LEFT JOIN atc a ON a.ingredient_rxcui = c.ingredient_key
LEFT JOIN (SELECT DISTINCT atc4, atc4_name FROM ref_ingredient_atc) an ON an.atc4 = a.atc4
LEFT JOIN route r ON r.ingredient_key = c.ingredient_key AND r.rn = 1
LEFT JOIN emp e ON e.ingredient_key = c.ingredient_key
LEFT JOIN seed s3 ON s3.level = 3 AND s3.code = c.multum_l3
LEFT JOIN seed s2 ON s2.level = 2 AND s2.code = c.multum_l2
LEFT JOIN ovr o ON o.ingredient_name = c.ingredient_name
