-- Needs: bound $csv. Gives the column names of the snapshot CSV (no rows).
SELECT * FROM read_csv($csv, header = true, all_varchar = true) LIMIT 0
