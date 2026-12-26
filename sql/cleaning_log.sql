-- Needs: arrived, complaints. Gives table 4: one row per month of every complaint in the CSV; kept rows are broken
-- down by what was missing or left out of a comparison.
SELECT a.month,
       a.arrived_n,
       coalesce(k.kept_n, 0)::BIGINT AS kept_n,
       a.other_n AS dropped_other_company_n,
       a.before_n AS dropped_before_period_n,
       coalesce(k.no_state_n, 0)::BIGINT AS no_state_n,
       coalesce(k.no_response_n, 0)::BIGINT AS no_response_n,
       coalesce(k.in_progress_n, 0)::BIGINT AS in_progress_n,
       coalesce(k.unmapped_n, 0)::BIGINT AS unmapped_n,
       coalesce(k.spike_n, 0)::BIGINT AS spike_n,
       coalesce(k.not_compared_n, 0)::BIGINT AS not_compared_n,
       coalesce(k.no_peer_n, 0)::BIGINT AS no_peer_n,
       coalesce(k.no_own_n, 0)::BIGINT AS no_own_n
FROM arrived AS a
LEFT JOIN (
    SELECT month, count(*) AS kept_n,
           sum((state = '')::INTEGER) AS no_state_n,
           sum(no_response::INTEGER) AS no_response_n,
           sum(in_progress::INTEGER) AS in_progress_n,
           sum((theme = $unmapped)::INTEGER) AS unmapped_n,
           sum(spike::INTEGER) AS spike_n,
           sum(not_compared::INTEGER) AS not_compared_n,
           sum((comparable AND NOT in_peer)::INTEGER) AS no_peer_n,
           sum((comparable AND NOT in_own)::INTEGER) AS no_own_n
    FROM complaints GROUP BY month
) AS k ON k.month = a.month
ORDER BY a.month
