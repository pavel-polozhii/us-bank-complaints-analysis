-- Needs: complaints. Gives table 1 of docs/prepare.md: bank x product_group x theme x month, sorted by the grain.
SELECT bank, product_group, theme, month, year, month_status, in_now,
       count(*)::BIGINT AS complaints_n,
       sum(closed::INTEGER)::BIGINT AS closed_n,
       sum(money::INTEGER)::BIGINT AS relief_money_n,
       sum(nonmoney::INTEGER)::BIGINT AS relief_nonmoney_n,
       sum(explanation::INTEGER)::BIGINT AS explanation_n,
       sum(late::INTEGER)::BIGINT AS late_n,
       sum(in_progress::INTEGER)::BIGINT AS in_progress_n,
       sum(spike::INTEGER)::BIGINT AS spike_n,
       sum(in_peer::INTEGER)::BIGINT AS peer_n,
       sum((in_peer AND money)::INTEGER)::BIGINT AS peer_money_n,
       sum((in_peer AND relief)::INTEGER)::BIGINT AS peer_relief_n,
       sum(exp_peer_money)::DOUBLE AS expected_peer_money_sum,
       sum(exp_peer_relief)::DOUBLE AS expected_peer_relief_sum
FROM complaints
GROUP BY bank, product_group, theme, month, year, month_status, in_now
ORDER BY bank, product_group, theme, month, year, month_status, in_now
