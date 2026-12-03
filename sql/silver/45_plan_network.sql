-- Pharmacy network breadth per plan and quarter (summarized from the SPUF network file at ingest).
SELECT
  release_quarter, CONTRACT_ID AS contract_id, PLAN_ID AS plan_id, SEGMENT_ID AS segment_id,
  TRY_CAST(n_pharmacies AS INTEGER) AS n_pharmacies,
  TRY_CAST(n_retail AS INTEGER) AS n_retail,
  TRY_CAST(n_mail AS INTEGER) AS n_mail,
  TRY_CAST(n_preferred_retail AS INTEGER) AS n_preferred_retail,
  TRY_CAST(n_in_area AS INTEGER) AS n_in_area,
  TRY_CAST(n_zipcodes AS INTEGER) AS n_zipcodes
FROM src_network_plan
