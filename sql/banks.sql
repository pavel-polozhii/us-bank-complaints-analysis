-- Needs: ref_banks, complaints. Gives table 3: one row per bank; cfpb_names in file order joined by ' | '.
SELECT b.bank,
       string_agg(b.company, ' | ' ORDER BY b.ord) AS cfpb_names,
       coalesce(any_value(k.first_month), '') AS first_month,
       coalesce(any_value(k.last_month), '') AS last_month,
       coalesce(max(nullif(b.ended, '')), '') AS ended
FROM ref_banks AS b
LEFT JOIN (SELECT bank, min(month) AS first_month, max(month) AS last_month FROM complaints GROUP BY bank) AS k
       ON k.bank = b.bank
GROUP BY b.bank
ORDER BY b.bank
