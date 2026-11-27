"""Build and execute notebooks/eu_regulatory_data_case_study.ipynb (short outputs, reads the DuckDB model)."""
import nbformat
from nbconvert.preprocessors import ExecutePreprocessor

from common import ROOT

NB = ROOT / "notebooks" / "eu_regulatory_data_case_study.ipynb"
md, code = nbformat.v4.new_markdown_cell, nbformat.v4.new_code_cell

CELLS = [
    md("# Trustworthy regulatory data - EU new-car registrations and CO2 submissions\n\n"
       "Case study for a **fictional EU regulatory data unit** (\"the Data Unit\"). Reference figures are **PUBLIC DATA** "
       "as published by Eurostat (`road_eqr_carpda`, CC BY 4.0); Member State submissions are **SIMULATED** (seed 42, "
       "1 record = 4 registrations) and never official data. Run `python run_all.py` first: this notebook reads the "
       "DuckDB model it builds."),
    code("import sys, duckdb, pandas as pd\nsys.path.insert(0, '../src')\nfrom common import DB\n"
         "con = duckdb.connect(str(DB), read_only=True)\nq = lambda s: con.execute(s).df()\npd.set_option('display.width', 140)"),
    md("## 1. Ingestion (M1): heterogeneous sources, one staged format\nEurostat JSON-stat and the SDMX TSV (flags glued "
       "to values) are staged separately, then compared cell by cell."),
    code("q('SELECT * FROM recon_eurostat_sources')"),
    code("q(\"SELECT source, COUNT(*) AS rows, MIN(extracted_at) AS extracted_at FROM stg_eurostat_tsv GROUP BY 1\")"),
    code("q('SELECT flag, cells, cells_eu27_2023_2025 FROM pub_eurostat_flags')"),
    md("## 2. Validation rules (M5)\nTwelve rules, one query each. Critical rules block on any failure, major rules "
       "above their threshold, warnings quarantine the value."),
    code("q('SELECT rule_id, rule_name, severity, rows_failed, ROUND(fail_rate * 100, 3) AS pct, lots_blocked FROM pub_validation_summary')"),
    code("q('SELECT status, COUNT(*) AS batches FROM batch_status GROUP BY 1 ORDER BY 2 DESC')"),
    md("**Events 1, 2, 7** - duplicate resubmission, unit error, CO2 = 0 default values:"),
    code("q(\"SELECT rule_id, batch_id, n_fail, ROUND(fail_rate, 3) AS fail_rate FROM validation_results "
         "WHERE (rule_id = 'R03' AND fail_rate = 1) OR (rule_id = 'R05' AND fail_rate > 0.9)\")"),
    code("q(\"SELECT rows_failed, ROUND(fail_rate * 100, 2) AS pct_of_thermal_rows, lots_blocked FROM pub_validation_summary WHERE rule_id = 'R08'\")"),
    md("## 3. Reconciliation with Eurostat (M5, M7)\nTolerance 3 % or 200 registrations; three layers trace each gap to a pipeline step."),
    code("q('SELECT * FROM pub_reconciliation_summary ORDER BY within_tolerance')"),
    code("q('SELECT country, year, ROUND(gap_pct * 100, 1) AS gap_pct, late_batches, status_after_revision FROM recon_escalation')"),
    md("**Event 3** - code list change: the naive mapping sends the retired code to OTHER."),
    code("q(\"SELECT layer, energy_group, submitted_scaled, eurostat_registrations, ROUND(gap_pct * 100, 1) AS gap_pct "
         "FROM pub_country_energy WHERE country = 'BE' AND year = 2025 AND energy_group IN ('PHEV', 'OTHER') ORDER BY 1, 2\")"),
    md("## 4. Exploratory analysis (M2)\nPublic EU trend (as published), then the simulated, validated submissions."),
    code("q('SELECT year, new_cars, ROUND(bev_share * 100, 1) AS bev_pct FROM pub_eu_trend WHERE year >= 2019')"),
    code("q('SELECT d.year, SUM(registrations) AS registrations, ROUND(SUM(co2_sum) / SUM(co2_n), 1) AS avg_co2 '\n"
         "  'FROM fact_registration JOIN dim_date d USING (date_key) GROUP BY 1 ORDER BY 1')"),
    md("**Event 5** - Simpson's paradox: the overall non-plug-in average rises while every mass segment falls."),
    code("q('SELECT * FROM an_simpson_scan WHERE simpson')"),
    code("q('SELECT year, mass_segment, ROUND(segment_share, 3) AS share, ROUND(avg_co2, 1) AS avg_co2 FROM pub_simpson_detail ORDER BY 2, 1')"),
    md("**Event 8** - false signal: the August dip is seasonal (month-on-month vs year-on-year alerts)."),
    code("q('SELECT * FROM pub_alerts_by_month WHERE month IN (7, 8, 9, 11, 12)')"),
    md("## 5. Basic machine learning (M2)\nRegression, clustering, classification - with metrics and limits (docs/methodology.md)."),
    code("q('SELECT model, metric, ROUND(value, 3) AS value FROM ml_metrics')"),
    code("q('SELECT cluster_name, string_agg(country, \\', \\' ORDER BY country) AS countries FROM pub_clusters GROUP BY 1 ORDER BY 1')"),
    md("**Event 6** - leakage: with `correction_round` (known only after the review) the classifier looks perfect; "
       "the column is excluded from the model."),
    code("q(\"SELECT metric, ROUND(value, 3) AS value FROM ml_metrics WHERE metric LIKE 'AUC%'\")"),
    md("## 6. Star vs snowflake (M6) and SQL optimisation (M4)"),
    code("q('SELECT * FROM model_comparison')"),
    code("q('SELECT query, ROUND(median_s, 3) AS median_s, same_result FROM opt_benchmark')"),
    md("## 7. Tests\nAll planted events are found, the false signal is not raised, the leak is excluded."),
    code("con.execute('SET VARIABLE scale = 4')\nt = q(open('../sql/99_tests.sql', encoding='utf-8').read())\n"
         "print(f'{t.passed.sum()} / {len(t)} tests passed')\nt[['test', 'passed']]"),
    md("*Independent case study based on public data · fictional organisation · not affiliated with any EU institution, employer or client.*"),
]


def main():
    nb = nbformat.v4.new_notebook(cells=CELLS, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
    ExecutePreprocessor(timeout=600, kernel_name="python3").preprocess(nb, {"metadata": {"path": str(NB.parent)}})
    for c in nb.cells:  # no local metadata in the published file
        c.get("metadata", {}).pop("execution", None)
    NB.parent.mkdir(exist_ok=True)
    nbformat.write(nb, NB)
    print(f"notebook executed -> {NB.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
