-- Purchase -> household-reported condition (CCSR category), via the condition-event link files.
-- EVENTYPE 8 = prescribed medicine; EVNTIDX matches PMED LINKIDX. Person-level; never exported.
SELECT l.data_year, l.dupersid, l.evntidx AS linkidx, l.condidx, c.icd10, c.ccsr1
FROM src_clnk l
JOIN src_cond c
  ON c.data_year = l.data_year AND c.dupersid = l.dupersid AND c.condidx = l.condidx
WHERE l.eventype = 8
