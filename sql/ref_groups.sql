-- Needs: bound $groups_csv (tests/reference/product_groups.csv). Makes: ref_groups(product, sub_product, product_group).
CREATE TEMP TABLE ref_groups AS
SELECT product, coalesce(sub_product, '') AS sub_product, product_group
FROM read_csv($groups_csv, header = true, all_varchar = true)
