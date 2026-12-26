-- Needs: bound $unmapped; kept. Reads nothing else.
-- Gives: the new names (docs/refresh.md, "Signals"): every distinct (product, issue, sub_issue) of kept complaints with
-- the theme $unmapped, no count, sorted by the signal line's text (product | issue | sub-issue).
SELECT DISTINCT product, issue, sub_issue
FROM kept
WHERE theme = $unmapped
ORDER BY product || ' | ' || issue || ' | ' || sub_issue
