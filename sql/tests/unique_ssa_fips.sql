SELECT ssa_county, COUNT(*) AS n FROM ssa_fips GROUP BY ssa_county HAVING COUNT(*) > 1
