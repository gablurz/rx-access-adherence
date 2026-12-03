-- Part D prescriber (NPI) x year: specialty, location, rurality and beneficiary mix.
SELECT
  CAST(data_year AS INTEGER) AS data_year, Prscrbr_NPI AS npi,
  Prscrbr_Ent_Cd AS entity_code, Prscrbr_Type AS specialty, Prscrbr_State_Abrvtn AS state,
  Prscrbr_State_FIPS AS state_fips, Prscrbr_Zip5 AS zip5,
  TRY_CAST(Prscrbr_RUCA AS DOUBLE) AS ruca,
  TRY_CAST(Tot_Clms AS DOUBLE) AS total_claims,
  TRY_CAST(Tot_Benes AS DOUBLE) AS total_benes,
  TRY_CAST(Brnd_Tot_Clms AS DOUBLE) AS brand_claims,
  TRY_CAST(LIS_Tot_Clms AS DOUBLE) AS lis_claims,
  TRY_CAST(MAPD_Tot_Clms AS DOUBLE) AS mapd_claims,
  TRY_CAST(PDP_Tot_Clms AS DOUBLE) AS pdp_claims
FROM src_prescriber
