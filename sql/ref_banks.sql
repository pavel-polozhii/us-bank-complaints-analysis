-- Needs: bound $banks_csv (tests/reference/banks.csv). Makes: ref_banks(company, bank, ended, ord), ord = file order.
CREATE TEMP TABLE ref_banks AS
SELECT company, bank, coalesce(ended, '') AS ended, row_number() OVER () AS ord
FROM read_csv($banks_csv, header = true, all_varchar = true)
