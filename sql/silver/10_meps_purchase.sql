-- One row per MEPS prescribed-medicine purchase (all data years), conformed:
--   * reserved negative codes -> NULL
--   * NDC -> RxCUI -> ingredient key (RxNav); falls back to the Multum generic name when
--     the NDC is missing (-15) or unknown to RxNorm
--   * record_type: drug (ingredient known) | supply (no Multum class: test strips, needles,
--     other non-drug items) | masked (AHRQ withholds the NDC and replaces the name with the
--     Multum class name for confidentiality; class is known, ingredient is not) | unmapped
--   * days supplied imputed when MEPS has "don't know" (-8): the person's own units/day for
--     the same ingredient, else the NDC median, else the ingredient median (PLAN.md section 5)
-- Person-level: stays in data/ and is never exported.
WITH base AS (
  SELECT
    p.data_year, p.dupersid, p.panel, p.purchrd, p.rxrecidx, p.linkidx,
    CASE WHEN LENGTH(p.rxndc) = 11 AND p.rxndc NOT LIKE '-%' THEN p.rxndc END AS ndc11,
    p.rxdrgnam, p.rxform, p.phartp1, p.impflag,
    CASE WHEN p.rxquanty > 0 THEN p.rxquanty END AS quantity,
    CASE WHEN p.rxdaysup > 0 THEN p.rxdaysup END AS days_reported,
    CASE WHEN p.rxbegyrx > 0 THEN p.rxbegyrx END AS begin_year,
    CASE WHEN p.rxbegmm BETWEEN 1 AND 12 THEN p.rxbegmm END AS begin_month,
    CASE WHEN p.tc1 > 0 THEN p.tc1 END AS tc1,
    CASE WHEN p.tc1s1 > 0 THEN p.tc1s1 END AS tc1s1,
    CASE WHEN p.tc1s1_1 > 0 THEN p.tc1s1_1 END AS tc1s1_1,
    CASE WHEN p.rx_oop >= 0 THEN p.rx_oop END AS oop,
    CASE WHEN p.rx_total >= 0 THEN p.rx_total END AS total_paid,
    CASE WHEN p.rx_medicare >= 0 THEN p.rx_medicare END AS medicare_paid,
    CASE WHEN p.rx_medicaid >= 0 THEN p.rx_medicaid END AS medicaid_paid,
    CASE WHEN p.rx_private >= 0 THEN p.rx_private END AS private_paid,
    p.perwt, p.varstr, p.varpsu,
    n.rxcui,
    COALESCE(c.ingredient_key, nm.ingredient_key) AS ingredient_key,
    CASE WHEN c.ingredient_key IS NOT NULL THEN 'ndc'
         WHEN nm.ingredient_key IS NOT NULL THEN 'name' END AS map_method,
    c.tty, c.is_branded, c.route_group
  FROM src_pmed p
  LEFT JOIN ref_ndc_rxcui n ON n.ndc11 = p.rxndc
  LEFT JOIN ref_rxcui_concept c ON c.rxcui = n.rxcui
  LEFT JOIN ref_name_ingredient nm ON nm.source = 'meps' AND nm.raw_name = p.rxdrgnam
),
upd AS (
  SELECT b.*, CASE WHEN quantity IS NOT NULL AND days_reported IS NOT NULL
                   THEN quantity / days_reported END AS units_per_day
  FROM base b
),
person_upd AS (
  SELECT dupersid, ingredient_key,
         PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY units_per_day) AS upd
  FROM upd WHERE units_per_day > 0 AND ingredient_key IS NOT NULL
  GROUP BY dupersid, ingredient_key
),
ndc_upd AS (
  SELECT ndc11, PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY units_per_day) AS upd
  FROM upd WHERE units_per_day > 0 AND ndc11 IS NOT NULL GROUP BY ndc11
),
ing_upd AS (
  SELECT ingredient_key, PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY units_per_day) AS upd
  FROM upd WHERE units_per_day > 0 AND ingredient_key IS NOT NULL GROUP BY ingredient_key
),
imp AS (
  SELECT u.*,
    CASE WHEN u.days_reported IS NOT NULL THEN u.days_reported
         WHEN u.quantity IS NOT NULL
           THEN ROUND(u.quantity / COALESCE(pu.upd, nu.upd, iu.upd)) END AS days_raw,
    CASE WHEN u.days_reported IS NOT NULL THEN 'reported'
         WHEN u.quantity IS NULL THEN NULL
         WHEN pu.upd IS NOT NULL THEN 'person'
         WHEN nu.upd IS NOT NULL THEN 'ndc'
         WHEN iu.upd IS NOT NULL THEN 'ingredient' END AS days_source
  FROM upd u
  LEFT JOIN person_upd pu ON pu.dupersid = u.dupersid AND pu.ingredient_key = u.ingredient_key
  LEFT JOIN ndc_upd nu ON nu.ndc11 = u.ndc11
  LEFT JOIN ing_upd iu ON iu.ingredient_key = u.ingredient_key
)
SELECT
  data_year, dupersid, panel, purchrd, rxrecidx, linkidx, ndc11, rxdrgnam, rxform, phartp1,
  impflag, quantity, days_reported,
  CAST(CASE WHEN days_raw IS NULL THEN NULL
            WHEN days_raw < 1 THEN 1
            WHEN days_raw > 365 THEN 365
            ELSE days_raw END AS INTEGER) AS days_supply,
  CASE WHEN days_source IN ('person', 'ndc', 'ingredient') THEN 1 ELSE 0 END AS days_imputed,
  days_source, begin_year, begin_month, tc1, tc1s1, tc1s1_1,
  oop, total_paid, medicare_paid, medicaid_paid, private_paid, perwt, varstr, varpsu,
  rxcui, ingredient_key, map_method, tty, is_branded, route_group,
  CASE WHEN ingredient_key IS NOT NULL THEN 'drug'
       WHEN tc1 IS NULL THEN 'supply'
       WHEN ndc11 IS NULL THEN 'masked'
       ELSE 'unmapped' END AS record_type
FROM imp
