-- MEPS person x ingredient episode within one panel (rounds 1-5, ~2 years). PLAN.md section 5.
-- Person-level: stays in data/, never exported; only class-level aggregates leave.
--   new_start        first purchase in round 2 or 3, person in scope in round 1 (washout), and
--                    reported start year (when present) not before the panel's first year
--   non_persistent   1 = no purchase of the ingredient in any later round; NULL = no follow-up
--                    (person not in scope after the first-purchase round)
--   outcome          persistent | switched_within_class (new ingredient, same Multum L2, first
--                    bought in the same or a later round) | switched_across_class (new
--                    ingredient in another class linked to a shared CCSR condition) | discontinued
-- Filter on new_start = 1 AND is_chronic = 1 AND non_persistent IS NOT NULL for the L1 label.
WITH pp AS (
  SELECT m.*, p.panel_start_year
  FROM meps_purchase m
  JOIN meps_person_panel p ON p.dupersid = m.dupersid AND p.panel = m.panel
  WHERE m.ingredient_key IS NOT NULL
    AND m.purchrd BETWEEN 1 AND 5
    AND m.data_year BETWEEN p.panel_start_year AND p.panel_start_year + 1
),
ep AS (
  SELECT panel, dupersid, ingredient_key,
         MIN(purchrd) AS first_round, MAX(purchrd) AS last_round,
         COUNT(DISTINCT purchrd) AS n_rounds_with_fill, COUNT(*) AS n_fills,
         MIN(begin_year) AS min_begin_year,
         SUM(days_supply) AS total_days_supply
  FROM pp GROUP BY panel, dupersid, ingredient_key
),
idx AS (
  SELECT e.panel, e.dupersid, e.ingredient_key,
         MIN(p.data_year) AS index_data_year,
         SUM(p.oop) AS index_oop, SUM(p.total_paid) AS index_total_paid,
         SUM(p.days_supply) AS index_days_supply,
         MAX(p.days_imputed) AS index_days_imputed,
         MAX(CASE WHEN p.is_branded THEN 1 ELSE 0 END) AS index_branded,
         MAX(CASE WHEN p.medicare_paid > 0 THEN 1 ELSE 0 END) AS index_medicare_paid,
         MAX(CASE WHEN p.medicaid_paid > 0 THEN 1 ELSE 0 END) AS index_medicaid_paid,
         MAX(CASE WHEN p.private_paid > 0 THEN 1 ELSE 0 END) AS index_private_paid,
         MIN(CASE WHEN p.begin_year IS NOT NULL AND p.begin_month IS NOT NULL
                  THEN p.begin_year * 12 + p.begin_month - 1 END) AS reported_start_month
  FROM ep e
  JOIN pp p ON p.panel = e.panel AND p.dupersid = e.dupersid
           AND p.ingredient_key = e.ingredient_key AND p.purchrd = e.first_round
  GROUP BY e.panel, e.dupersid, e.ingredient_key
),
cls AS (
  SELECT ingredient_key, ingredient_name, multum_l1, multum_l1_name, multum_l2, multum_l2_name,
         multum_l3, multum_l3_name, atc4, route_group, is_chronic, chronic_clinical,
         chronic_empirical
  FROM ingredient_class
),
within_sw AS (
  SELECT e.panel, e.dupersid, e.ingredient_key,
         MAX(1) AS within_class_switch,
         MAX(CASE WHEN o.first_round > e.first_round THEN 1 ELSE 0 END) AS within_class_switch_later
  FROM ep e
  JOIN cls ec ON ec.ingredient_key = e.ingredient_key
  JOIN ep o ON o.panel = e.panel AND o.dupersid = e.dupersid
           AND o.ingredient_key <> e.ingredient_key AND o.first_round >= e.first_round
  JOIN cls oc ON oc.ingredient_key = o.ingredient_key
  WHERE ec.multum_l2 IS NOT NULL AND oc.multum_l2 = ec.multum_l2
  GROUP BY e.panel, e.dupersid, e.ingredient_key
),
pcond AS (
  SELECT DISTINCT p.panel, p.dupersid, p.ingredient_key, c.ccsr1
  FROM pp p
  JOIN meps_purchase_condition c
    ON c.data_year = p.data_year AND c.dupersid = p.dupersid AND c.linkidx = p.linkidx
  WHERE c.ccsr1 IS NOT NULL AND c.ccsr1 NOT LIKE '-%'
),
cross_sw AS (
  SELECT e.panel, e.dupersid, e.ingredient_key, MAX(1) AS across_class_switch
  FROM ep e
  JOIN cls ec ON ec.ingredient_key = e.ingredient_key
  JOIN pcond ic ON ic.panel = e.panel AND ic.dupersid = e.dupersid
               AND ic.ingredient_key = e.ingredient_key
  JOIN ep o ON o.panel = e.panel AND o.dupersid = e.dupersid
           AND o.ingredient_key <> e.ingredient_key AND o.first_round >= e.first_round
  JOIN cls oc ON oc.ingredient_key = o.ingredient_key
  JOIN pcond occ ON occ.panel = o.panel AND occ.dupersid = o.dupersid
                AND occ.ingredient_key = o.ingredient_key AND occ.ccsr1 = ic.ccsr1
  WHERE COALESCE(oc.multum_l2, -1) <> COALESCE(ec.multum_l2, -2)
  GROUP BY e.panel, e.dupersid, e.ingredient_key
),
idx_cond AS (  -- most frequent condition linked to the index ingredient (for "by disease")
  SELECT panel, dupersid, ingredient_key, MIN(ccsr1) AS index_ccsr
  FROM pcond GROUP BY panel, dupersid, ingredient_key
),
lab AS (
  SELECT e.*, p.panel_start_year, p.inscope_round1, p.last_inscope_round, p.died,
         p.institutionalized,
         CASE WHEN e.first_round IN (2, 3) AND p.inscope_round1 = 1
               AND (e.min_begin_year IS NULL OR e.min_begin_year >= p.panel_start_year)
              THEN 1 ELSE 0 END AS new_start,
         CASE WHEN p.last_inscope_round <= e.first_round THEN NULL
              WHEN e.last_round > e.first_round THEN 0 ELSE 1 END AS non_persistent
  FROM ep e
  JOIN meps_person_panel p ON p.dupersid = e.dupersid AND p.panel = e.panel
)
SELECT
  l.panel, l.dupersid, l.ingredient_key, c.ingredient_name,
  c.multum_l1, c.multum_l1_name, c.multum_l2, c.multum_l2_name, c.multum_l3, c.multum_l3_name,
  c.atc4, c.route_group, c.is_chronic, c.chronic_clinical, c.chronic_empirical,
  l.panel_start_year, l.first_round, l.last_round, l.n_rounds_with_fill, l.n_fills,
  l.total_days_supply, l.last_inscope_round, l.died, l.institutionalized,
  l.new_start, l.non_persistent,
  CASE WHEN l.non_persistent IS NULL THEN NULL
       WHEN l.non_persistent = 0 THEN 'persistent'
       WHEN w.within_class_switch = 1 THEN 'switched_within_class'
       WHEN x.across_class_switch = 1 THEN 'switched_across_class'
       ELSE 'discontinued' END AS outcome,
  COALESCE(w.within_class_switch, 0) AS within_class_switch,
  COALESCE(w.within_class_switch_later, 0) AS within_class_switch_later,
  COALESCE(x.across_class_switch, 0) AS across_class_switch,
  ic.index_ccsr,
  -- discrete-time survival in rounds (interval-censored: only the round is known)
  l.last_round - l.first_round AS rounds_to_last_fill,
  l.last_inscope_round - l.first_round AS rounds_followed,
  rs.start_month AS index_round_start_month,
  CASE WHEN i.reported_start_month BETWEEN rs.start_month AND rs.end_month
       THEN i.reported_start_month ELSE rs.start_month END AS start_month,
  rl.end_month AS last_fill_round_end_month,
  rc.end_month AS followup_end_month,
  i.index_data_year, i.index_oop, i.index_total_paid, i.index_days_supply,
  i.index_days_imputed, i.index_branded,
  i.index_medicare_paid, i.index_medicaid_paid, i.index_private_paid,
  i.index_oop * 30.0 / NULLIF(i.index_days_supply, 0) AS index_oop_per_30d,
  i.index_oop / NULLIF(i.index_total_paid, 0) AS index_oop_share,
  pp.age_baseline, pp.sex, pp.racethx, pp.region_baseline, pp.povcat_baseline,
  pp.inscov_baseline, pp.medicare_baseline, pp.medicaid_baseline, pp.health_baseline,
  pp.longwt, pp.varstr, pp.varpsu, pp.stra9624, pp.psu9624
FROM lab l
JOIN meps_person_panel pp ON pp.dupersid = l.dupersid AND pp.panel = l.panel
LEFT JOIN cls c ON c.ingredient_key = l.ingredient_key
LEFT JOIN idx i ON i.panel = l.panel AND i.dupersid = l.dupersid
               AND i.ingredient_key = l.ingredient_key
LEFT JOIN within_sw w ON w.panel = l.panel AND w.dupersid = l.dupersid
                     AND w.ingredient_key = l.ingredient_key
LEFT JOIN cross_sw x ON x.panel = l.panel AND x.dupersid = l.dupersid
                    AND x.ingredient_key = l.ingredient_key
LEFT JOIN idx_cond ic ON ic.panel = l.panel AND ic.dupersid = l.dupersid
                     AND ic.ingredient_key = l.ingredient_key
LEFT JOIN meps_person_round rs ON rs.panel = l.panel AND rs.dupersid = l.dupersid
                              AND rs.round = l.first_round
LEFT JOIN meps_person_round rl ON rl.panel = l.panel AND rl.dupersid = l.dupersid
                              AND rl.round = l.last_round
LEFT JOIN meps_person_round rc ON rc.panel = l.panel AND rc.dupersid = l.dupersid
                              AND rc.round = l.last_inscope_round
