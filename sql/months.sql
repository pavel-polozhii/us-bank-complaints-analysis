-- Needs: bound $first_date, $snapshot_day, $max_date, $closed_after_days, $complete_after_days, $now_months.
-- Makes: months(month, status, in_now), one row per calendar month from the first month to the snapshot's month.
-- Ages are counted from the snapshot day. The last closed month is the latest closed one; in_now = the now_months
-- months ending with it.
CREATE TEMP TABLE months AS
WITH m AS (
    SELECT CAST(g AS DATE) AS start_day,
           strftime(g, '%Y-%m') AS month,
           date_diff('day', last_day(CAST(g AS DATE)), CAST($snapshot_day AS DATE)) AS age
    FROM generate_series(CAST($first_date AS DATE),
                         greatest(CAST($snapshot_day AS DATE), CAST($max_date AS DATE)),
                         INTERVAL 1 MONTH) AS t(g)
), s AS (
    SELECT *, CASE WHEN age >= $closed_after_days THEN 'closed'
                   WHEN age >= $complete_after_days THEN 'complete'
                   ELSE 'recent' END AS status
    FROM m
), l AS (
    SELECT *, max(CASE WHEN status = 'closed' THEN start_day END) OVER () AS last_closed_start FROM s
)
SELECT month, status,
       CASE WHEN start_day <= last_closed_start
                 AND start_day > last_closed_start - to_months(CAST($now_months AS INTEGER))
            THEN 'yes' ELSE 'no' END AS in_now
FROM l
