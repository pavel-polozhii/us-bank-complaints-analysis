-- Needs: complaints. Gives table 2: closed months with a state; bank x state x product_group x period, where period is
-- the year and, for in_now months, also 'now' (UNNEST puts such a complaint in two rows).
SELECT bank, state, product_group, period,
       count(*)::BIGINT AS complaints_n,
       sum(closed::INTEGER)::BIGINT AS closed_n,
       sum(money::INTEGER)::BIGINT AS relief_money_n,
       sum(nonmoney::INTEGER)::BIGINT AS relief_nonmoney_n,
       sum(in_own::INTEGER)::BIGINT AS own_n,
       sum((in_own AND money)::INTEGER)::BIGINT AS own_money_n,
       sum((in_own AND relief)::INTEGER)::BIGINT AS own_relief_n,
       sum(exp_own_money)::DOUBLE AS expected_own_money_sum,
       sum(exp_own_relief)::DOUBLE AS expected_own_relief_sum
FROM (
    SELECT *, unnest(CASE WHEN in_now = 'yes' THEN [CAST(year AS VARCHAR), 'now'] ELSE [CAST(year AS VARCHAR)] END) AS period
    FROM complaints
    WHERE month_status = 'closed' AND state <> ''
)
GROUP BY bank, state, product_group, period
ORDER BY bank, state, product_group, period
