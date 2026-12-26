-- Needs: bound $csv, $first_date, $unmapped, $default_sub_product, $late_value, $r_explanation, $r_money, $r_nonmoney,
-- $r_untimely, $r_in_progress; ref_banks, ref_groups, ref_themes, months; registered cfg_states(state),
-- cfg_spikes(bank, from_day, to_day; ISO date text), cfg_not_compared(product_group). Reads the CSV (kept rows only), nothing else.
-- Makes: kept, one row per kept complaint with every per-complaint field of docs/prepare.md (comparison fields come in
-- comparisons.sql), plus sub_issue and day (DATE) for the signals (unmapped_names.sql, spike_days.sql). product_group is NULL for an unknown product (checked by unknown_products.sql).
-- Joins are plain equalities; every condition lives in CASE or WHERE (a condition inside LEFT JOIN ON was 400x slower).
CREATE TEMP TABLE kept AS
WITH src AS (
    SELECT "Date received" AS d,
           coalesce("Product", '') AS product,
           coalesce("Sub-product", '') AS sub_product,
           coalesce("Issue", '') AS issue,
           coalesce("Sub-issue", '') AS sub_issue,
           coalesce("State", '') AS state_raw,
           coalesce("Company response to consumer", '') AS resp,
           coalesce("Timely response?", '') AS timely,
           b.bank
    FROM read_csv($csv, header = true, all_varchar = true) AS r
    JOIN ref_banks AS b ON b.company = r."Company"
    WHERE "Date received" >= $first_date
), j AS (
    SELECT s.*, substr(s.d, 1, 7) AS month,
           coalesce(e.product_group, df.product_group) AS product_group,
           coalesce(t.theme, $unmapped) AS theme
    FROM src AS s
    LEFT JOIN ref_groups AS e ON e.product = s.product AND e.sub_product = s.sub_product
    LEFT JOIN ref_groups AS df ON df.product = s.product AND df.sub_product = $default_sub_product
    LEFT JOIN ref_themes AS t ON t.product = s.product AND t.issue = s.issue AND t.sub_issue = s.sub_issue
), f AS (
    SELECT j.bank, j.month, CAST(substr(j.d, 1, 4) AS INTEGER) AS year, j.product_group, j.theme, j.issue,
           j.product, j.sub_issue, CAST(j.d AS DATE) AS day,
           CASE WHEN j.state_raw IN (SELECT state FROM cfg_states) THEN j.state_raw ELSE '' END AS state,
           j.resp = $r_money AS money,
           j.resp = $r_nonmoney AS nonmoney,
           j.resp = $r_explanation AS explanation,
           j.resp IN ($r_explanation, $r_money, $r_nonmoney, $r_untimely) AS closed,
           j.resp = $r_in_progress AS in_progress,
           j.resp = '' AS no_response,
           j.timely = $late_value AS late,
           EXISTS (SELECT 1 FROM cfg_spikes AS sp
                   WHERE sp.bank = j.bank AND CAST(j.d AS DATE) BETWEEN CAST(sp.from_day AS DATE) AND CAST(sp.to_day AS DATE)) AS spike,
           coalesce(j.product_group IN (SELECT product_group FROM cfg_not_compared), false) AS not_compared,
           m.status AS month_status, m.in_now
    FROM j
    JOIN months AS m ON m.month = j.month
)
SELECT *, (closed AND month_status = 'closed' AND NOT not_compared AND NOT spike) AS comparable,
       (money OR nonmoney) AS relief
FROM f
