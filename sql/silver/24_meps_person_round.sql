-- MEPS person x panel x round with calendar start/end (months since year 0) and in-scope flag.
-- Round dates come from the longitudinal file (reserved codes -> NULL). Never exported.
WITH r AS (
  SELECT panel, dupersid, 1 AS rnd, begrfy1 AS beg_y, begrfm1 AS beg_m, endrfy1 AS end_y, endrfm1 AS end_m,
         inscop1 AS inscop FROM src_long
  UNION ALL
  SELECT panel, dupersid, 2, begrfy2, begrfm2, endrfy2, endrfm2, inscop2 FROM src_long
  UNION ALL
  SELECT panel, dupersid, 3, begrfy3, begrfm3, endrfy3, endrfm3, inscop3 FROM src_long
  UNION ALL
  SELECT panel, dupersid, 4, begrfy4, begrfm4, endrfy4, endrfm4, inscop4 FROM src_long
  UNION ALL
  SELECT panel, dupersid, 5, begrfy5, begrfm5, endrfy5, endrfm5, inscop5 FROM src_long
)
SELECT
  panel, dupersid, rnd AS round,
  CASE WHEN beg_y > 0 AND beg_m BETWEEN 1 AND 12 THEN beg_y * 12 + beg_m - 1 END AS start_month,
  CASE WHEN end_y > 0 AND end_m BETWEEN 1 AND 12 THEN end_y * 12 + end_m - 1 END AS end_month,
  CASE WHEN inscop = 1 THEN 1 ELSE 0 END AS in_scope
FROM r
