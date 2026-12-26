"""Builds the test sample `tests/fixtures/raw/complaints.csv.zip` (+ `.meta.json`) from the real snapshot in `raw/`.

Run once: `.venv/bin/python -m tests.fixtures.make_sample`. Real rows only, picked by a fixed
rule (no randomness), so the sample is the same every time it is rebuilt from the same snapshot:
- per listed company and year 2019–2026: the `PER_BANK_YEAR` complaints with the smallest md5 of `Complaint ID`;
- two dense cells, so comparisons have neighbours: every complaint of 2024-03 with issue "Managing an account"
  (checking) or the purchase-dispute sub-issue (cards);
- every border case: each product | sub-product pair and each product | issue | sub-issue triple
  of the listed banks since 2020 (one complaint each), open complaints of every age band, spike days, the template
  wave, territories and an empty state, empty response, empty issue, untimely response, late answers, Capital One
  after Discover ended, SunTrust and BB&T, and some complaints of other companies (all months for the log).
"""
import csv
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import duckdb

from src import settings

PER_BANK_YEAR = 25
OTHER_COMPANY_PER_MONTH = 1
HERE = Path(__file__).resolve().parent


def main():
    cfg = settings.load()
    raw = settings.REPO_ROOT / cfg["download"]["raw_dir"]
    zip_path = raw / "complaints.csv.zip"
    meta = json.loads((raw / "complaints.csv.zip.meta.json").read_text())
    banks = [r["company"] for r in csv.DictReader(open(settings.REPO_ROOT / "tests/reference/banks.csv"))]
    out = HERE / "raw"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zip_path) as z:
            csv_path = z.extract(cfg["source"]["member"], tmp)
        con = duckdb.connect()
        con.execute("CREATE TABLE b AS SELECT *, md5(\"Complaint ID\") h FROM read_csv(?, header=true, all_varchar=true) "
                    "WHERE Company IN (SELECT unnest(?))", [csv_path, banks])
        con.execute("CREATE TABLE o AS SELECT *, md5(\"Complaint ID\") h FROM read_csv(?, header=true, all_varchar=true) "
                    "WHERE Company NOT IN (SELECT unnest(?))", [csv_path, banks])
        S = "DATE '2026-11-11'"
        picks = f"""
        SELECT "Complaint ID" id FROM (SELECT *, row_number() OVER (PARTITION BY Company, left("Date received", 4) ORDER BY h) rn
          FROM b WHERE "Date received" >= '2019-01-01') WHERE rn <= {PER_BANK_YEAR}
        UNION SELECT "Complaint ID" FROM b WHERE left("Date received", 7) = '2024-03' AND (
          (Product = 'Checking or savings account' AND Issue = 'Managing an account')
          OR "Sub-issue" = 'Credit card company isn''t resolving a dispute about a purchase on your statement')
        UNION SELECT min_by("Complaint ID", h) FROM b WHERE "Date received" >= '2020-01-01' GROUP BY Product, "Sub-product"
        UNION SELECT min_by("Complaint ID", h) FROM b WHERE "Date received" >= '2020-01-01' GROUP BY Product, Issue, "Sub-issue"
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY ({S} - "Date received"::DATE) // 10 ORDER BY h) rn
          FROM b WHERE "Company response to consumer" = 'In progress') WHERE rn <= 3
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY Company, "Date received" ORDER BY h) rn FROM b
          WHERE (Company = 'CAPITAL ONE FINANCIAL CORPORATION' AND "Date received" BETWEEN '2025-01-16' AND '2025-01-19')
             OR (Company = 'WELLS FARGO & COMPANY' AND "Date received" BETWEEN '2022-12-19' AND '2023-02-03')
             OR (Company = 'PNC Bank N.A.' AND "Date received" BETWEEN '2020-03-30' AND '2020-09-02')) WHERE rn <= 2
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY left("Date received", 7) ORDER BY h) rn FROM b
          WHERE "Sub-issue" = 'Threatened or suggested your credit would be damaged' AND "Date received" >= '2025-06-01') WHERE rn <= 3
        UNION SELECT min_by("Complaint ID", h) FROM b WHERE "Date received" >= '2020-01-01' GROUP BY State
        UNION SELECT "Complaint ID" FROM b WHERE "Date received" >= '2020-01-01' AND ("Company response to consumer" IS NULL
          OR Issue IS NULL OR "Company response to consumer" = 'Untimely response')
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY Company ORDER BY h) rn FROM b
          WHERE "Timely response?" = 'No' AND "Date received" >= '2020-01-01') WHERE rn <= 5
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY left("Date received", 7) ORDER BY h) rn FROM b
          WHERE Company IN ('CAPITAL ONE FINANCIAL CORPORATION', 'DISCOVER BANK') AND "Date received" BETWEEN '2026-02-01' AND '2026-05-31') WHERE rn <= 10
        UNION SELECT "Complaint ID" FROM (SELECT *, row_number() OVER (PARTITION BY Company, left("Date received", 7) ORDER BY h) rn FROM b
          WHERE Company IN ('SUNTRUST BANKS, INC.', 'BB&T CORPORATION', 'TRUIST FINANCIAL CORPORATION')
            AND "Date received" BETWEEN '2019-12-01' AND '2020-03-31') WHERE rn <= 5
        """
        con.execute(f"CREATE TABLE pick AS {picks}")
        cols = ", ".join(f'"{c}"' for c in cfg["prepare"]["columns"])
        con.execute(f"""CREATE TABLE sample AS
          SELECT {cols} FROM b WHERE "Complaint ID" IN (SELECT id FROM pick)
          UNION ALL SELECT {cols} FROM (SELECT *, row_number() OVER (PARTITION BY left("Date received", 7) ORDER BY h) rn FROM o)
            WHERE rn <= {OTHER_COMPANY_PER_MONTH}""")
        n = con.execute("SELECT count(*) FROM sample").fetchone()[0]
        member = Path(tmp) / cfg["source"]["member"]
        member.unlink()
        con.execute(f"COPY (SELECT * FROM sample ORDER BY \"Complaint ID\"::BIGINT) TO '{member}' (HEADER, DELIMITER ',')")
    # the sample keeps the real snapshot's day; size and etag describe the sample zip itself
        target = out / "complaints.csv.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(member, cfg["source"]["member"])
        member_size = member.stat().st_size
    sample_meta = dict(meta, size=target.stat().st_size, etag='"sample-of-' + meta["etag"].strip('"') + '"',
                       member_size=member_size)
    (out / "complaints.csv.zip.meta.json").write_text(json.dumps(sample_meta, indent=2), encoding="utf-8")
    print(f"sample: {n} rows, {target.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
