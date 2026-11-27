"""Run the SQL layer in DuckDB (data/model/eu_regulatory.duckdb).

    python src/run_sql.py            # 01 -> 06 (staging, validation, reconciliation, models, analysis)
    python src/run_sql.py bench      # 07 optimisation benchmark (median of 5 runs + EXPLAIN ANALYZE)
    python src/run_sql.py tests      # 99 tests (exit code 1 if any test fails)
"""
import os
import re
import statistics
import sys
import time

import duckdb
import pandas as pd

from common import DB, MODEL, ROOT, SCALE, eurostat_long, fetch_date

SQL = ROOT / "sql"
STEPS = ["01_raw_to_staged", "02_validation_rules", "03_reconciliation", "04_star_schema",
         "05_snowflake_variant", "06_analysis"]


def connect():
    MODEL.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)  # SQL files use paths relative to the repository root
    con = duckdb.connect(str(DB))
    con.execute(f"SET VARIABLE scale = {SCALE}")
    for var, src in [("estat_json_at", "eurostat_carpda_json"), ("estat_tsv_at", "eurostat_carpda_tsv")]:
        con.execute(f"SET VARIABLE {var} = '{fetch_date(src).replace('T', ' ').rstrip('Z')}'")
    return con


def run_file(con, name):
    t = time.perf_counter()
    con.execute((SQL / f"{name}.sql").read_text(encoding="utf-8"))
    print(f"{name:24s} {time.perf_counter() - t:6.1f}s")


def build():
    con = connect()
    raw = eurostat_long()
    con.register("raw_eurostat_json_df", raw)
    con.execute("CREATE OR REPLACE TABLE raw_eurostat_json AS SELECT * FROM raw_eurostat_json_df")
    for s in STEPS:
        run_file(con, s)
    con.close()


def bench():
    con = connect()
    text = (SQL / "07_optimization.sql").read_text(encoding="utf-8")
    blocks = re.split(r"^-- @query (\w+)\s*$", text, flags=re.M)[1:]
    queries = dict(zip(blocks[0::2], blocks[1::2]))
    rows, results = [], {}
    for name, q in queries.items():
        q = q.strip().rstrip(";")
        times = []
        for _ in range(5):
            t = time.perf_counter()
            results[name] = con.execute(q).df()
            times.append(time.perf_counter() - t)
        plan = con.execute("EXPLAIN ANALYZE " + q).fetchall()[0][1]
        scans = re.findall(r"READ_PARQUET|PARQUET_SCAN|TABLE_SCAN", plan)
        files = re.findall(r"Total Files Read:\s*(\d+)", plan)
        rows.append({"query": name, "median_s": statistics.median(times), "runs": 5,
                     "parquet_scans": len(scans), "files_read": sum(map(int, files)) if files else None})
    same = results["slow"].round(9).equals(results["optimized"].round(9))
    df = pd.DataFrame(rows)
    df["same_result"] = same
    con.register("b", df)
    con.execute("CREATE OR REPLACE TABLE opt_benchmark AS SELECT * FROM b")
    print(df.to_string(index=False))
    con.close()


def tests():
    con = connect()
    res = con.execute((SQL / "99_tests.sql").read_text(encoding="utf-8")).df()
    con.close()
    bad = res[~res.passed]
    print(f"tests: {len(res) - len(bad)}/{len(res)} passed")
    for r in bad.itertuples():
        print(f"  FAIL {r.test}: {r.detail}")
    return 1 if len(bad) else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "build"
    sys.exit({"build": build, "bench": bench, "tests": tests}[mode]() or 0)
