# SQL of prepare

## Purpose

Every query of `src/prepare.py` as its own file in `sql/`, run by DuckDB in this order. Parameters are bound
(`$name`; `prepare.py` binds only the ones a file mentions) or come from temporary tables: `ref_*` from
`tests/reference/`, `cfg_*` (registered from `config/settings.yaml`), and the tables the earlier files made. Joins are
plain equalities; conditions live in `CASE` / `WHERE` / `EXISTS`, never in `LEFT JOIN ... ON`.

## Files

| File | Needs | Makes / gives |
|---|---|---|
| `sql/ref_banks.sql` | `$banks_csv` | table `ref_banks` (company, bank, ended, ord = file order) |
| `sql/ref_groups.sql` | `$groups_csv` | table `ref_groups` (product, sub_product, product_group) |
| `sql/ref_themes.sql` | `$themes_csv` | table `ref_themes` (product, issue, sub_issue, theme; empty = `''`) |
| `sql/header.sql` | `$csv` | no rows; its column names are checked against `prepare.columns` |
| `sql/scan_all.sql` | `$csv`, `$first_date`, `ref_banks` | table `arrived` per month: all rows, other-company rows, before-period rows, bad-date rows, latest date. The only full scan; keeps counts only |
| `sql/months.sql` | `$first_date`, `$snapshot_day`, `$max_date`, `$closed_after_days`, `$complete_after_days`, `$now_months` | table `months` (month, status, in_now) from the first month to the snapshot's month |
| `sql/load_kept.sql` | `$csv`, `$first_date`, `$unmapped`, `$default_sub_product`, `$late_value`, `$r_*`, `ref_*`, `months`, `cfg_states`, `cfg_spikes`, `cfg_not_compared` | table `kept`: the kept complaints (about 866 000 on the real snapshot) with every per-complaint field, plus `sub_issue` and `day` (`DATE` of `Date received`) read only by the two signal files; empty CSV fields become `''` |
| `sql/unknown_products.sql` | `kept` | products with no group row; any row = refusal |
| `sql/comparisons.sql` | `$min_cell_n`, `kept` | table `complaints` = `kept` + in_peer / in_own and the expected shares |
| `sql/by_bank.sql` | `complaints` | sheet table `by_bank`, sorted by the grain |
| `sql/by_state.sql` | `complaints` | sheet table `by_state` (a `now` month is in two rows through `UNNEST`) |
| `sql/banks.sql` | `ref_banks`, `complaints` | sheet table `banks` |
| `sql/cleaning_log.sql` | `$unmapped`, `arrived`, `complaints` | sheet table `cleaning_log` |
| `sql/meta_values.sql` | `$unmapped`, `arrived`, `months`, `complaints` | one row of the numbers `meta` needs |
| `sql/unmapped_names.sql` | `$unmapped`, `kept` | only with `signals=True`: distinct (product, issue, sub_issue) with the theme `Unmapped`, sorted by the line text, the new names of `docs/refresh.md` |
| `sql/spike_days.sql` | `$first_date`, `$max_date`, `$window_days`, `$multiple`, `$min_complaints`, `kept`, `cfg_spikes` | only with `signals=True`: (bank, day, n, median_n) of the new spike days, sorted by bank and day; calendar from `$first_date` to `$max_date` × the banks of `kept`, a day without complaints = 0 |

## Decisions the contract left open

- A date is good when it has 10 characters and parses as `YYYY-MM-DD`; an empty date is bad (refusal).
- The CSV is scanned twice (`scan_all`, `load_kept`), each time with only the columns used; on the real snapshot the
  whole run takes about 7 s on a laptop, peak memory about 1 GB.
- `$default_sub_product` (`*`) is read from `prepare.default_sub_product` in the settings.
- The unzipped CSV lives in a temporary folder that is removed (5.8 GB on disk while it runs).
