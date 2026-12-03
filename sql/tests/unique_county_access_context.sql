SELECT fips, release_quarter, COUNT(*) AS n FROM county_access_context
GROUP BY fips, release_quarter HAVING COUNT(*) > 1
