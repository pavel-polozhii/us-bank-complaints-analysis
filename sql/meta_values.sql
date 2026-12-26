-- Needs: bound $unmapped; arrived, months, complaints. One row of the numbers table 5 (meta) needs.
SELECT
    (SELECT sum(arrived_n) FROM arrived)::BIGINT AS rows_in_snapshot,
    (SELECT max(max_date) FROM arrived) AS max_date_received,
    (SELECT max(month) FROM months WHERE status = 'closed') AS last_closed_month,
    (SELECT max(month) FROM months WHERE status IN ('closed', 'complete')) AS last_complete_month,
    (SELECT min(month) FROM months WHERE in_now = 'yes') AS now_from,
    (SELECT max(month) FROM months WHERE in_now = 'yes') AS now_to,
    (SELECT count(*) FROM complaints
      WHERE month = (SELECT max(month) FROM months WHERE status IN ('closed', 'complete'))
        AND theme = $unmapped)::BIGINT AS unmapped_last_complete_n,
    (SELECT count(*) FROM complaints
      WHERE month = (SELECT max(month) FROM months WHERE status IN ('closed', 'complete')))::BIGINT AS kept_last_complete_n
