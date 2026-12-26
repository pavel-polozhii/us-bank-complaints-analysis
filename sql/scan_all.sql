-- Needs: bound $csv, $first_date; ref_banks. One scan over every row of the snapshot, nothing kept in memory but the
-- counts. Makes: arrived(month, arrived_n, other_n, before_n, bad_dates_n, max_date).
-- A date is good when it has 10 characters and parses as YYYY-MM-DD; an empty date is bad.
CREATE TEMP TABLE arrived AS
SELECT
    substr("Date received", 1, 7) AS month,
    count(*)::BIGINT AS arrived_n,
    sum((NOT coalesce("Company" IN (SELECT company FROM ref_banks), false))::INTEGER)::BIGINT AS other_n,
    sum((coalesce("Company" IN (SELECT company FROM ref_banks), false)
         AND "Date received" < $first_date)::INTEGER)::BIGINT AS before_n,
    sum((NOT (coalesce(length("Date received") = 10 AND try_strptime("Date received", '%Y-%m-%d') IS NOT NULL, false)
              AND coalesce(length("Date sent to company") = 10
                           AND try_strptime("Date sent to company", '%Y-%m-%d') IS NOT NULL, false))
        )::INTEGER)::BIGINT AS bad_dates_n,
    max("Date received") AS max_date
FROM read_csv($csv, header = true, all_varchar = true)
GROUP BY 1
