"""Rebuild everything from scratch:  pip install -r requirements.txt  then  python run_all.py
Steps: public data -> simulation -> SQL 01-06 -> SQL 07 benchmark -> ML -> SQL 99 tests -> catalogue -> docs ->
Power BI project -> dashboard -> PDF -> notebook. Stops at the first failing step."""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = [["src/fetch_public.py"], ["src/simulate_submissions.py"], ["src/run_sql.py"], ["src/run_sql.py", "bench"],
         ["src/ml_basics.py"], ["src/run_sql.py", "tests"], ["src/build_catalog.py"], ["src/build_docs.py"],
         ["src/build_powerbi.py"], ["src/build_dashboard.py"], ["src/build_pdf.py"], ["src/build_notebook.py"]]

if __name__ == "__main__":
    t0 = time.time()
    for step in STEPS:
        print(f"\n== {' '.join(step)}", flush=True)
        r = subprocess.run([sys.executable, *step], cwd=ROOT)
        if r.returncode:
            sys.exit(f"step failed: {' '.join(step)}")
    print(f"\nall steps done in {time.time() - t0:.0f}s")
