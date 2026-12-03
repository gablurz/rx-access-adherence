-- MEPS DUA / PLAN.md section 3: person-level MEPS tables carry no sub-regional geography and no
-- keys from plan, prescriber or county files.
SELECT table_name, column_name FROM information_schema.columns
WHERE table_name IN ('meps_purchase', 'meps_person_year', 'meps_person_panel',
                     'person_drug_episodes', 'person_drug_years')
  AND (LOWER(column_name) LIKE '%fips%' OR LOWER(column_name) LIKE '%county%'
       OR LOWER(column_name) LIKE '%zip%' OR LOWER(column_name) LIKE '%npi%'
       OR LOWER(column_name) LIKE '%formulary%' OR LOWER(column_name) LIKE '%contract%'
       OR LOWER(column_name) LIKE '%svi%' OR LOWER(column_name) LIKE '%hpsa%')
