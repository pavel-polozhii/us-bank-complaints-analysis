-- Needs: kept. Gives the products of kept complaints that have no row in product_groups.csv (neither exact nor default).
SELECT DISTINCT product FROM kept WHERE product_group IS NULL ORDER BY product
