-- Rounds run 1-9: panels 23 and 24 were extended to 9 rounds during COVID (episodes use 1-5).
SELECT data_year, rxrecidx, days_supply, purchrd FROM meps_purchase
WHERE days_supply < 1 OR days_supply > 365 OR purchrd NOT BETWEEN 1 AND 9
   OR (days_imputed = 1 AND days_reported IS NOT NULL)
