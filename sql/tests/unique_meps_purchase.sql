-- One row per MEPS purchase record per data year.
SELECT data_year, rxrecidx, COUNT(*) AS n FROM meps_purchase
GROUP BY data_year, rxrecidx HAVING COUNT(*) > 1
