-- Outcome must agree with the persistence label; new starts begin in round 2 or 3.
SELECT panel, dupersid, ingredient_key, non_persistent, outcome, new_start, first_round
FROM person_drug_episodes
WHERE (non_persistent = 0 AND outcome <> 'persistent')
   OR (non_persistent = 1 AND outcome NOT IN ('switched_within_class', 'switched_across_class',
                                              'discontinued'))
   OR (non_persistent IS NULL AND outcome IS NOT NULL)
   OR (new_start = 1 AND first_round NOT IN (2, 3))
   OR last_round < first_round
