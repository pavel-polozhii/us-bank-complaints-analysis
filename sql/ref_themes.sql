-- Needs: bound $themes_csv (tests/reference/themes.csv). Makes: ref_themes(product, issue, sub_issue, theme); an empty issue or sub-issue is ''.
CREATE TEMP TABLE ref_themes AS
SELECT product, coalesce(issue, '') AS issue, coalesce(sub_issue, '') AS sub_issue, theme
FROM read_csv($themes_csv, header = true, all_varchar = true)
