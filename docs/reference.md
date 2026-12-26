# Mapping tables: `tests/reference/`

## Purpose

Every mapping the numbers depend on, in one place, as CSV: which company names are which bank, which
product name belongs to which product group across the CFPB renames of 2017-04 and 2023-08, and which
issue / sub-issue is which theme. Prepare reads them from here; the tests compare prepare with them.
Every change is reviewed before it is committed. Every row carries a `reason`.

## Location

| File | Key | Columns |
|---|---|---|
| `banks.csv` | `company` (exact CFPB name) | `bank` (short name on the dashboard; predecessors carry the successor's name), `ended` (`YYYY-MM` of the last month of a series that stopped, else empty), `reason` |
| `product_groups.csv` | `product` + `sub_product`; `sub_product` = `*` is the product's default, the other rows are exceptions | `product_group` (11 values), `reason` |
| `themes.csv` | `product` + `issue` + `sub_issue` (an empty issue or sub-issue = empty string; 3 complaints since 2020 have no issue) | `theme`, `reason` |

A complaint gets the group of its exact product | sub-product row if there is one, else the `*` row of its product
(13 new pairs appeared at these banks since 09.2023, verified); a product without a `*` row
stops the run.

Built from every name of the 16 banks (with predecessors) since 2020 in the 2026-11-11 snapshot: 18
companies, 77 product | sub-product pairs, 621 product | issue | sub-issue triples (verified).

## Rules

- Product groups: Checking and savings, Credit card, Prepaid card, Credit reporting, Debt collection,
  Student loan, Personal loan, Vehicle loan, Money transfer, Mortgage, Other. The pre-2023 combined
  `Credit card or prepaid card` splits by sub-product (general-purpose and store cards → Credit card, the rest
  → Prepaid card). Credit repair and debt settlement go to Other in both eras, because in 2023-08 they moved to
  the new product `Debt or credit management` (→ Other).
- Issues are **not** merged across the 2023-08 rename: the rename hit every bank on the same days, so a
  comparison inside group × issue × year is fair under either name.
- Themes are for display and filtering only; the expected shares are adjusted by product group and issue,
  never by theme. "Purchase dispute" is exactly the sub-issue "Credit card company isn't resolving a dispute
  about a purchase on your statement" (it occurs only under credit card sub-products, verified). Credit
  reporting and debt collection keep one theme each ("Credit reports", "Debt collection"); they are left out of
  the comparisons by product group, not by theme.
- A name missing from a table is not an error in prepare: a missing theme becomes `Unmapped` (counted in the
  log and in `meta`); an unknown product stops the run; an unknown sub-product of a known product takes the product's `*` group.

## How the drafts were made

The theme and group drafts were generated from the snapshot's name lists by keyword rules (first match on
the sub-issue, then on the issue) and then corrected by hand; the rules are not part of the project, only
the resulting rows are. Each row's `reason` says which rule placed it.

## Links

Read by prepare (`sql/ref_banks.sql`, `sql/ref_groups.sql`, `sql/ref_themes.sql`), by `tests/oracle.py` and by
the tests. The twelve themes and eleven groups were approved on a plain-words list with shares on 2026-11-11.
