-- Transpiled from sql/gold/30_prescriber_drug_volume.sql (DuckDB -> Snowflake) by sqlglot.
-- Needs the silver tables it reads; 04_load.sql loads gold only, so this
-- is the in-warehouse rebuild path once silver is staged too.
CREATE OR REPLACE TABLE GOLD.PRESCRIBER_DRUG_VOLUME AS
/* Part D prescriber (NPI) x ingredient x year with specialty, state, rurality and drug class. */
/* Track B; public CMS data, cells < 11 suppressed at source. ingredient_key is NULL for drug */
/* names that could not be mapped (kept so coverage can be measured by claims). */
SELECT
  d.data_year,
  d.npi,
  d.ingredient_key,
  c.ingredient_name,
  c.multum_l1,
  c.multum_l1_name,
  c.multum_l2,
  c.multum_l2_name,
  c.multum_l3,
  c.multum_l3_name,
  c.atc4,
  c.route_group,
  c.is_chronic,
  d.claims,
  d.fills_30d,
  d.days_supply,
  d.drug_cost,
  d.benes_upper,
  d.claims_65plus,
  d.claims_brand_name,
  p.specialty,
  p.entity_code,
  p.state,
  p.state_fips,
  p.zip5,
  p.ruca,
  p.total_claims AS prescriber_total_claims,
  p.lis_claims AS prescriber_lis_claims
FROM prescriber_drug AS d
LEFT JOIN prescriber AS p
  ON p.data_year = d.data_year AND p.npi = d.npi
LEFT JOIN ingredient_class AS c
  ON c.ingredient_key = d.ingredient_key;
