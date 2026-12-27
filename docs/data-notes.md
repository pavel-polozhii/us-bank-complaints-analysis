# Data notes

Facts measured on the CFPB snapshot of 2026-11-11 (`Last-Modified: Wed, 11 Nov 2026 10:18:01 GMT`,
`etag "b04b33d8655bbccfb3208b21133d211e-44"`, 365 564 894 bytes, one member `complaints.csv` of
5 787 700 937 bytes), verified with DuckDB queries over the unzipped CSV. "16 banks" = the bank list of
`tests/reference/` without the predecessors. They decide the definitions in `docs/prepare.md`.

## Snapshot

- 19 080 438 complaints, 2011-12-01 … 2026-11-11 (verified). 16 banks since 2020: 866 086 (verified).
- Reading the whole CSV into a DuckDB in-memory table took 8.3 GB of memory on a laptop (verified,
  `/usr/bin/time -l`). A GitHub runner has 8 GB: read the CSV with a filter, never materialise all of it.
- Unzipping takes 14 s on a laptop (verified).
- On a GitHub runner (private repo, run 43085505939, 2026-11-11, `checks/runner_probe.py`; verified): the host
  answered our signature `200`; download 1.3 s; unzip 52 s; 12.6 GB free disk before, 6.9 GB after unzipping;
  scanning the whole CSV with DuckDB (count by date) 6.8 s, peak memory 0.26 GB. The fallback (read the
  zip as a stream) is not needed.
- Whether `Last-Modified` changes every day: one value seen so far (2026-11-11); second day, to check.

## Company response

- Since 2020, 16 banks (verified): explanation 647 490, non-monetary relief 112 988, monetary relief
  97 952, in progress 7 644, untimely response 10, empty 2.
- `Timely response? = No`: 4 149 since 2020 at the 16 banks (4 150 with SunTrust and BB&T) (verified).
- Every open complaint (`In progress`) is marked timely `Yes` (7 644 of 7 644, verified): "timely" is not
  final until the complaint is closed.

## Open complaints by age (snapshot day minus date received, 16 banks + predecessors, since 2020)

| Age, days | Complaints | In progress |
|---|---|---|
| 0–29 | 11 343 | 44.3% |
| 30–39 | 5 125 | 22.4% |
| 40–49 | 5 915 | 14.4% |
| 50–59 | 5 342 | 8.2% |
| 60–99 | 22 137 | 0.69% |
| 100–149 | 27 361 | 0.07% |
| 150+ | 789 105 | 0.00% |

PNC is slower: 3.9% still open at 90–120 days (387 complaints) (verified). Hence a month counts as closed
100 days after its end.

## Late arrival

Complaints per week back from the snapshot day (16 banks): 235, 1 292, 3 950, 4 383, 3 989, 3 869, 3 930,
3 836 (verified). The last two weeks are incomplete; hence a month counts as complete 30 days after its end.

## Renamed products

Products of the 16 banks since 2020 with first and last date (verified): `Credit card or prepaid card`
ends 2023-08-25, `Credit card` starts 2023-08-17; `Credit reporting, credit repair services, or other
personal consumer reports` ends 2023-08-25, `Credit reporting or other personal consumer reports` starts
2023-08-25; `Payday loan, title loan, or personal loan` ends 2023-08-24, `Payday loan, title loan, personal
loan, or advance loan` starts 2023-08-25; `Prepaid card` and `Debt or credit management` start 2023-08-25
and 2023-08-29. Distinct pairs since 2020: product | sub-product 77, product | issue 212, product | issue |
sub-issue 621. New issue `Debanking` under checking/savings since 2026-10-30 (4 complaints); under credit cards it
is absent from the 2026-11-11 snapshot and appears in later ones.

## Bank series

- Truist: 1 complaint in 2020-01, 42 in 2020-02, 146 in 2020-03; SunTrust 84 / 53 and BB&T 62 / 43 in
  January / February 2020, none after 2020-02-28 (verified).
- Discover: last complaint 2026-03-25; from 2026-04 Capital One alone (verified).
- Ally credit cards: 219 (2023), 225 (2024), 163 (2025), 1 (2026) (verified).

## Spikes

Rule: a day on which a bank got more than 5 times the median of its daily counts over
the 90 days before it (days without complaints count as 0) and at least 50 complaints. On the snapshot since
2020 it finds 11 episodes, 22 days, and nothing else (verified):

| Bank | Days | Complaints |
|---|---|---|
| PNC | 2020-04-27, 04-29, 05-28…05-29, 06-01, 06-11, 06-17, 06-30…07-01 | 50, 60, 112, 52, 52, 57, 102 |
| Wells Fargo | 2022-12-20…12-21 | 382 |
| Wells Fargo | 2023-01-19…01-25 | 4 220 |
| Wells Fargo | 2023-02-01…02-02 | 505 |
| Capital One | 2025-01-17…01-18 | 4 189 (3 793 "Managing an account") |

At 4 times it adds Bank of America 2023-07-12 (184) and more Wells Fargo days of 2023-01/02; at 8 times it
keeps only the core of each episode. PNC 2020 is a plateau: 332, 318, 1 065, 1 062, 458 complaints in
April–August against ~120 a month, the daily rule sees only some of its days, so the settings list
excludes PNC 2020-04…2020-08 whole.

## Template waves

- Sub-issue "Threatened or suggested your credit would be damaged": 36.5 a month in 2024; 1 532 in
  2025-12; 75 in 2026-09 (verified).
- In 2026, complaints sharing a ZIP and a day with another of the 16 banks: debt collection with debt type
  "I do not know" 52.8%, cards and accounts 13.5% (verified; ZIPs are often masked to three digits, so this
  overstates real packets).

## States

Since 2020 at the 16 banks, state is empty for 0.99% of complaints and takes 60 values (verified); outside
50 states + DC: empty 8 572, PR 1 353, AE 231, AP 181, VI 145, "UNITED STATES MINOR OUTLYING ISLANDS" 77,
GU 51, AA 24, MP 6, AS 4.

## Card purchase disputes

Share of sub-issue "Credit card company isn't resolving a dispute about a purchase on your statement"
among credit card complaints (verified): 2020 22.9%, 2021 22.2%, 2022 20.1%, 2023 20.5%, 2024 20.9%,
2025 22.9%, 2026 29.6%.
