-- Needs: bound $first_date, $max_date, $window_days, $multiple, $min_complaints; kept (bank, day); registered
-- cfg_spikes(bank, from_day, to_day; ISO date text). Reads nothing else.
-- Gives: the new spike days (docs/refresh.md, "Signals"): (bank, day, n, median_n) sorted by bank and day. Calendar =
-- every day from $first_date to $max_date x every bank of kept, a day without complaints = 0; median_n = median of the
-- bank's $window_days days before; candidates from $first_date + $window_days on; n > $multiple x median_n and
-- n >= $min_complaints; days inside a cfg_spikes range are left out.
-- Joins are plain equalities; every condition lives in CASE or WHERE (see load_kept.sql).
WITH cal AS (
    SELECT b.bank, CAST(t.g AS DATE) AS day
    FROM (SELECT DISTINCT bank FROM kept) AS b
    CROSS JOIN generate_series(CAST($first_date AS DATE), CAST($max_date AS DATE), INTERVAL 1 DAY) AS t(g)
), daily AS (
    SELECT bank, day, count(*)::BIGINT AS n FROM kept GROUP BY bank, day
), c AS (
    SELECT cal.bank, cal.day, coalesce(d.n, 0)::BIGINT AS n
    FROM cal
    LEFT JOIN daily AS d ON d.bank = cal.bank AND d.day = cal.day
), w AS (
    SELECT *, median(n) OVER (PARTITION BY bank ORDER BY day
                              ROWS BETWEEN $window_days PRECEDING AND 1 PRECEDING) AS median_n
    FROM c
)
SELECT bank, day, n, median_n
FROM w
WHERE day >= CAST($first_date AS DATE) + $window_days
  AND n > $multiple * median_n
  AND n >= $min_complaints
  AND NOT EXISTS (SELECT 1 FROM cfg_spikes AS sp
                  WHERE sp.bank = w.bank AND w.day BETWEEN CAST(sp.from_day AS DATE) AND CAST(sp.to_day AS DATE))
ORDER BY bank, day
