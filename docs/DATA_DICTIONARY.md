# Data dictionary

Phase 2 fills this in. For each gold table: grain, keys, column definitions, source lineage, and whether the table may leave `data/` (aggregated + small-cell-checked) or must stay local (person-level MEPS).

| Table | Grain | Exportable |
|---|---|---|
| `person_drug_episodes` | MEPS person × ingredient × panel | **No** |
| `plan_drug_access` | formulary × RxCUI × quarter | Yes |
| `prescriber_drug_volume` | NPI × ingredient × year | Yes (public CMS data) |
| `county_access_context` | county FIPS × year | Yes |
| `class_profile` | drug class (× payer) | Yes, after small-cell check |
