-- Needs: bound $min_cell_n; kept. Makes: complaints = kept + the comparison fields per complaint.
-- Cell = product_group x issue x year over comparable complaints. peer: the other banks in the cell; own: the same bank
-- in the cell (itself included). A side counts only when it has at least min_cell_n comparable complaints; otherwise
-- in_peer / in_own is false and the expected shares are 0.0.
-- Makes: complaints(kept columns, in_peer, exp_peer_money, exp_peer_relief, in_own, exp_own_money, exp_own_relief).
CREATE TEMP TABLE complaints AS
WITH bank_cell AS (
    SELECT product_group, issue, year, bank, count(*)::BIGINT AS n,
           sum(money::INTEGER)::BIGINT AS m, sum(relief::INTEGER)::BIGINT AS r
    FROM kept WHERE comparable GROUP BY ALL
), cell AS (
    SELECT *, sum(n) OVER w AS cell_n, sum(m) OVER w AS cell_m, sum(r) OVER w AS cell_r
    FROM bank_cell WINDOW w AS (PARTITION BY product_group, issue, year)
), c AS (
    SELECT k.*,
           x.n AS own_cell_n, x.m AS own_cell_m, x.r AS own_cell_r,
           x.cell_n - x.n AS oth_n, x.cell_m - x.m AS oth_m, x.cell_r - x.r AS oth_r
    FROM kept AS k
    LEFT JOIN cell AS x ON x.product_group = k.product_group AND x.issue = k.issue
                       AND x.year = k.year AND x.bank = k.bank
)
SELECT * EXCLUDE (own_cell_n, own_cell_m, own_cell_r, oth_n, oth_m, oth_r),
       coalesce(comparable AND oth_n >= $min_cell_n, false) AS in_peer,
       CASE WHEN comparable AND oth_n >= $min_cell_n THEN oth_m::DOUBLE / oth_n ELSE 0.0 END AS exp_peer_money,
       CASE WHEN comparable AND oth_n >= $min_cell_n THEN oth_r::DOUBLE / oth_n ELSE 0.0 END AS exp_peer_relief,
       coalesce(comparable AND own_cell_n >= $min_cell_n, false) AS in_own,
       CASE WHEN comparable AND own_cell_n >= $min_cell_n THEN own_cell_m::DOUBLE / own_cell_n ELSE 0.0 END AS exp_own_money,
       CASE WHEN comparable AND own_cell_n >= $min_cell_n THEN own_cell_r::DOUBLE / own_cell_n ELSE 0.0 END AS exp_own_relief
FROM c
