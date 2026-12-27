# How 16 large US banks handle customer complaints

An analysis of the CFPB Consumer Complaint Database: when a customer of a large US bank complains to the
Consumer Financial Protection Bureau, how does the bank close the complaint, and how different are banks
**on the same problems**? Python and SQL (DuckDB) download, clean and aggregate the data; the results go to a
Google Sheet; a Tableau Public dashboard reads it.

**Dashboard:** [US Bank Complaints on Tableau Public](https://public.tableau.com/app/profile/test7526/viz/USBankComplaints_17947034304970/Handling)
(two tabs: Handling, and Disputes and delays). The findings below use the snapshot of 2026-11-11; the
dashboard gives the date of its own snapshot under "Data as of".

## The question

A complaint count alone says more about a bank's size than about how it treats customers. This project compares
how each bank **closes** complaints (with monetary relief, with other relief, or with an explanation only) against
what other banks do for complaints about the same product, the same issue and the same year.

## Data

- [CFPB Consumer Complaint Database](https://www.consumerfinance.gov/data-research/consumer-complaints/), full
  export `complaints.csv.zip` (19 080 438 complaints, 2011-12 … 2026-11, snapshot of 2026-11-11).
- Banks: the 15 banks with the most complaints since 2020 plus HSBC: Capital One, JPMorgan Chase, Bank of America,
  Wells Fargo, Citibank, Synchrony, American Express, Discover, U.S. Bank, TD Bank, Truist, Ally, Barclays, Goldman
  Sachs, PNC, HSBC: 866 348 complaints since 2020-01.
- The CFPB notes: "This database is not a statistical sample of consumers' experiences in the marketplace."

## Definitions

- **Relief**: the complaint was closed "with monetary relief" or "with non-monetary relief". **This is the bank's
  own label**: the CFPB publishes how the company says it responded. Monetary relief is the main measure; the
  meaning of non-monetary relief changed at some banks over the years.
- **Closed month**: at least 100 days have passed since the month ended (counted from the snapshot date). Shares of
  answers and of late answers use closed months only: in the snapshot, 22% of complaints aged 30–39 days are still
  open, and every open complaint is marked "timely". **Complete month**: at least 30 days, because complaints reach the
  database late, so volumes use complete months only.
- **"Now"**: the last 12 closed months (2025-08 … 2026-07 in this snapshot).
- **Expected share**: for each complaint, the share of relief at the *other* 15 banks for the same product group,
  issue and year; summed over a bank's complaints, it says what the bank's relief rate would be if it handled each
  complaint like its peers. On the state map the comparison is with **the same bank** nationwide, so a state's colour
  does not just reflect which banks are big there. A cell with fewer than 30 comparable complaints gets no
  expected share.
- **Not compared:** credit reporting and debt collection (the bank is a data supplier or a collector there, and both
  carry waves of template complaints). They stay in the counts.
- **Little data:** a share under 100 complaints is not shown; 100–299 is marked "limited data" or "•".

## What was cleaned, and why

| Step | Why |
|---|---|
| Product names mapped across the CFPB renames of 2017-04 and 2023-08 into 11 product groups | otherwise a rename looks like a trend |
| SunTrust and BB&T counted as Truist; Discover's series ends in 2026-03 (its complaints then go to Capital One) | mergers |
| Days of mass complaints left out of the comparisons (Capital One 2025-01-17…18, Wells Fargo 2022-12/2023-01/02, PNC 2020-04…08) | one-off events would distort the expected shares |
| Territories, military codes and empty states kept in the counts but off the map | the map shows 50 states + DC |
| 2019 and earlier dropped | one answer vocabulary since 2018, one rename since, Truist complete from 2020 |

Every dropped or flagged complaint is counted per month in the `cleaning_log` table.

## Findings (snapshot of 2026-11-11)

Each finding is written for the person who runs complaint handling at a bank: what to compare yourself with, and
what to watch. "Now" is 2025-08 … 2026-07; every number was recounted from the raw rows.

1. **On the same problems, Bank of America pays out more than twice as often as its peers, and JPMorgan Chase about
   half as often.** Monetary relief now: Bank of America 33.0% against an expected 12.6% (16 730 complaints),
   Chase 9.4% against 16.5% (19 324). Bank of America is 2.0–2.7 times its expected share in every year since 2020,
   and the gap holds inside each product: checking 37.4% vs 11.1%, credit cards 35.6% vs 17.7%. The raw complaint
   count would never show this: the two banks receive similar numbers of complaints.
2. **Unresolved card purchase disputes jumped from a fifth to almost a third of credit card complaints, and they
   are paid out less often.** January–September: 20.7% in 2024, 21.9% in 2025, 29.6% in 2026. Disputes grew 92%,
   other card complaints 28%. The rise is at every card issuer (Ally, which nearly stopped issuing cards,
   aside), not a product rename, not a template wave and not the season; with the mix of banks held constant it is
   still 29.4%. Closed disputes with monetary relief fell from 34.7% (January–July 2024) to 26.1% (January–July
   2026), at every one of the 8 large issuers.
3. **The state barely matters; the bank does. Georgia is the exception.** Against the same bank's own nationwide
   rate, the 28 states with at least 1 000 compared complaints sit within −1.8 … +2.1 points, typically within one,
   while banks' monetary relief on the same comparison ranges from 3% to 33%. Smaller states swing further on few
   complaints. Georgia is the only state below the same banks' norm in every year from 2020 to 2026: now 12.4%
   against an expected 14.2% (5 190 complaints), at 9 of the 10 banks there.
4. **Late answers are breakdowns that switch on and off, not a trait of a bank, so they need a monthly watch.**
   The other 15 banks together answer late in 0.4–1.2 complaints per thousand (0.04% in March–July 2025, 0.12% in
   March–July 2026). Synchrony answered late in 7.0% of closed complaints in March–July 2026 (495 of 7 086), against
   0.25% a year earlier, with 9.5% in March. Five such episodes account for 83% of all late answers since 2020; a
   yearly average hides them.

## How it runs

```bash
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m src.download     # the full CFPB archive into raw/
.venv/bin/python -m src.prepare      # raw/ -> data/sheets/ (five tables)
.venv/bin/python -m checks.full      # independent recount of every cell
.claude/check.sh                     # tests on the committed sample
```

Every definition is in `docs/prepare.md`; every threshold in `config/settings.yaml`; every mapping in
`tests/reference/`.

This repository is a published snapshot of a separate private working repository. In that repository, a weekly
GitHub Actions run repeats download, checks, prepare and recount, then writes the Google Sheet (`docs/refresh.md`).
Scheduled writes to the dashboard's sheet start on 2027-01-01.

## Data terms

The complaint data is published by the CFPB; per the
[CFPB website policy](https://www.consumerfinance.gov/privacy/website-privacy-policy/), "Information created by the
CFPB is in the public domain and you may reproduce, publish, or otherwise use it without the Bureau's permission."
Source: Consumer Financial Protection Bureau, Consumer Complaint Database.

## How this was built

I designed this analysis and ran it as a product: the requirements, the plan, the acceptance
rules and every decision are mine. The code was written by Claude, Anthropic's AI model,
working from that plan under rules I set: work moves on only when measured checks pass,
every fix comes with a test that would have caught it, and nothing ships until it passes
those checks, and no code ships until I have reviewed it myself. In the working repository Claude is credited as
co-author on every code commit, and the weekly data refresh is committed by GitHub Actions.

## License

Code: MIT (`LICENSE`).
