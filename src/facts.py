"""Key figures read from the DuckDB model, shared by the dashboard, the PDF, Power BI and the generated docs.
Nothing is typed in by hand: every number in the deliverables comes from here (or from the tables it reads).
Writes data/model/facts.json."""
import json

import duckdb
import yaml

from common import DB, MODEL, ROOT, fetch_date


def one(con, q):
    return con.execute(q).fetchone()


def collect(con=None):
    own = con is None
    con = con or duckdb.connect(str(DB), read_only=True)
    f = {}
    f["extracted_json"] = fetch_date("eurostat_carpda_json")[:10]
    f["extracted_tsv"] = fetch_date("eurostat_carpda_tsv")[:10]
    f["records_received"] = one(con, "SELECT COUNT(*) FROM stg_vehicles")[0]
    f["records_validated"] = one(con, "SELECT COUNT(*) FROM vehicles_validated")[0]
    f["batches"], f["batches_failed"] = one(con, "SELECT COUNT(*), SUM(CAST(failed AS INT)) FROM batch_status")
    f["batches_passed"] = f["batches"] - f["batches_failed"]
    f["pass_rate"] = f["batches_passed"] / f["batches"]
    f["status"] = dict(con.execute("SELECT status, COUNT(*) FROM batch_status GROUP BY 1").fetchall())
    f["rules"] = con.execute("SELECT rule_id, rule_name, dimension, severity, rows_checked, rows_failed, fail_rate, "
                             "lots_blocked FROM pub_validation_summary ORDER BY rule_id").df().to_dict("records")
    f["corrections"] = one(con, "SELECT COUNT(*) FROM corrections")[0]
    rs = {r[0]: r[1:] for r in con.execute("SELECT layer, within_tolerance, outside_tolerance FROM pub_reconciliation_summary").fetchall()}
    f["within_tol_naive"], f["within_tol_validated"], f["within_tol_revised"] = rs["naive"][0], rs["validated"][0], rs["revised"][0]
    f["escalation"] = con.execute("SELECT country, year, gap, gap_pct, late_batches, status_after_revision FROM recon_escalation "
                                  "ORDER BY country").df().to_dict("records")
    f["naive_outside"] = con.execute("SELECT country, year, gap_pct FROM reconciliation WHERE layer = 'naive' AND "
                                     "status = 'outside_tolerance' ORDER BY country").df().to_dict("records")
    f["estat_sources"] = dict(zip(["cells", "value_mismatches", "flag_mismatches", "missing"],
                                  one(con, "SELECT * FROM recon_eurostat_sources")))
    # events
    f["e1_batch"], f["e1_rows"] = one(con, "SELECT batch_id, n_fail FROM validation_results WHERE rule_id = 'R03' AND fail_rate = 1")
    f["e1_original"] = one(con, f"SELECT replaces_batch FROM stg_submissions WHERE batch_id = '{f['e1_batch']}'")[0]
    f["e1_gap_naive"] = one(con, "SELECT gap_pct FROM reconciliation WHERE layer = 'naive' AND gap_pct > 0.03")[0]
    f["e2_batch"], f["e2_rows"] = one(con, "SELECT batch_id, n_fail FROM validation_results WHERE rule_id = 'R05' AND fail_rate > 0.9")
    f["e3_country"], f["e3_year"], f["e3_rows"], f["e3_batches"] = one(con, "SELECT country, year, SUM(n_fail), COUNT(*) FILTER (WHERE n_fail > 0) "
                                                                      "FROM validation_results WHERE rule_id = 'R10' GROUP BY ALL HAVING SUM(n_fail) > 0")
    f["e3_phev_naive"], f["e3_phev_valid"] = one(con, f"""
        SELECT SUM(CASE WHEN naive_energy = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*), SUM(CASE WHEN energy_group = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*)
        FROM stg_vehicles WHERE country = '{f['e3_country']}' AND year = {f['e3_year']}""")
    f["e3_phev_prev"] = one(con, f"SELECT phev_share FROM pub_co2_country_year WHERE country = '{f['e3_country']}' AND year = {f['e3_year'] - 1}")[0]
    r8 = [r for r in f["rules"] if r["rule_id"] == "R08"][0]
    f["e7_rows"], f["e7_rate"] = r8["rows_failed"], r8["fail_rate"]
    f["e8_naive"], f["e8_yoy"], f["e8_cm"] = one(con, "SELECT naive_mom_alerts, yoy_alerts, country_months FROM pub_alerts_by_month WHERE month = 8")
    f["simpson"] = con.execute("SELECT * FROM an_simpson_scan WHERE simpson").df().to_dict("records")[0]
    f["simpson_detail"] = con.execute("SELECT year, mass_segment, segment_share, avg_co2 FROM pub_simpson_detail ORDER BY year, mass_segment").df().to_dict("records")
    f["ml"] = {r[0]: r[1] for r in con.execute("SELECT metric, value FROM ml_metrics").fetchall()}
    f["clusters"] = con.execute("SELECT cluster_name, string_agg(country, ', ' ORDER BY country) AS countries, COUNT(*) AS n "
                                "FROM pub_clusters GROUP BY 1 ORDER BY 1").df().to_dict("records")
    f["reg_coefs"] = dict(con.execute("SELECT term, coefficient FROM ml_regression_coefs").fetchall())
    f["opt"] = con.execute("SELECT query, median_s, same_result FROM opt_benchmark").df().set_index("query").to_dict("index")
    f["model_comparison"] = con.execute("SELECT * FROM model_comparison").df().to_dict("records")
    # public figures (as published by Eurostat)
    f["eu_trend"] = con.execute("SELECT * FROM pub_eu_trend ORDER BY year").df().to_dict("records")
    f["big3"] = con.execute("SELECT country, year, new_cars, bev, bev_share, flags FROM pub_country_public "
                            "WHERE country IN ('DE','FR','IT') AND year >= 2024 ORDER BY country, year").df().to_dict("records")
    f["flags_eu27"] = dict(con.execute("SELECT flag, cells_eu27_2023_2025 FROM pub_eurostat_flags").fetchall())
    f["co2_by_year"] = con.execute("SELECT d.year, SUM(co2_sum) / SUM(co2_n) AS co2, SUM(registrations) AS reg FROM fact_registration "
                                   "JOIN dim_date d USING (date_key) GROUP BY 1 ORDER BY 1").df().to_dict("records")
    con.execute("SET VARIABLE scale = 4")
    f["tests"] = con.execute((ROOT / "sql" / "99_tests.sql").read_text(encoding="utf-8")).df()[["test", "passed", "detail"]].to_dict("records")
    cat = ROOT / "catalog"
    f["n_metrics"] = len(yaml.safe_load((cat / "metrics.yaml").read_text(encoding="utf-8")))
    f["n_datasets"] = len(yaml.safe_load((cat / "datasets.yaml").read_text(encoding="utf-8")))
    if own:
        con.close()
    f = json.loads(json.dumps(f, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    (MODEL / "facts.json").write_text(json.dumps(f, indent=1), encoding="utf-8")
    return f


if __name__ == "__main__":
    f = collect()
    print({k: f[k] for k in ["pass_rate", "within_tol_validated", "e1_batch", "e2_batch", "e3_country", "n_metrics"]})


def issues(f):
    """Data issues log (format of an earlier data-quality case study): one entry per issue pattern, numbers read from the model."""
    r = {x["rule_id"]: x for x in f["rules"]}

    def n(rule):
        v = int(r[rule]["rows_failed"])
        return f"{v:,}" if v >= 5 or v == 0 else "<5"

    flags = f["flags_eu27"]
    return [
        dict(id="DI-01", title="Corrected batch appended instead of replacing the original", dataset="sim_submissions / sim_vehicles",
             rule="R03 uniqueness", evidence=f"{f['e1_batch']} repeats all {f['e1_rows']:,} vehicles of {f['e1_original']}; country-year {f['e1_gap_naive']:+.1%} vs Eurostat before deduplication",
             impact="Overstated registrations", action="Keep first occurrence, reject the duplicate batch; ask for replace semantics", status="Resolved (deduplicated)"),
        dict(id="DI-02", title="Mass declared in tonnes", dataset="sim_vehicles", rule="R05 range",
             evidence=f"{f['e2_batch']}: {f['e2_rows']:,} rows below 500 kg (100 % of the batch)", impact="Mass and mass-segment analysis wrong for one batch",
             action="x1000 after confirmation; logged in corrections", status="Resolved (corrected)"),
        dict(id="DI-03", title="Retired energy code still used after a code list change", dataset="sim_code_lists / sim_vehicles", rule="R10 domain",
             evidence=f"{f['e3_country']} {f['e3_year']}: {f['e3_rows']:,} rows in {f['e3_batches']} batches use PHEV (retired); naive plug-in share {f['e3_phev_naive']:.0%} instead of {f['e3_phev_valid']:.1%}",
             impact="False drop in a published share", action="Resolve codes against the version valid at registration; documented crosswalk", status="Resolved (crosswalk)"),
        dict(id="DI-04", title="Batches filed after the deadline", dataset="sim_submissions", rule="R11 timeliness",
             evidence="; ".join(f"{e['late_batches']} ({e['country']}-{e['year']} gap {e['gap_pct']:+.1%})" for e in f["escalation"]),
             impact="Country-year below Eurostat by more than 3 %", action="Escalate; load in the revision cycle; mark figures provisional", status="Open until revision"),
        dict(id="DI-05", title="CO2 = 0 g/km on thermal and hybrid cars (default value)", dataset="sim_vehicles", rule="R08 consistency",
             evidence=f"{n('R08')} rows ({f['e7_rate']:.2%} of thermal rows), spread over all Member States", impact="Average CO2 biased downwards",
             action="Quarantine the value, keep the row for counts; ask for the real value", status="Mitigated"),
        dict(id="DI-06", title="Missing mass", dataset="sim_vehicles", rule="R04 completeness",
             evidence=f"{n('R04')} rows; {r['R04']['lots_blocked']} batches above the 1 % threshold", impact="Mass-based analyses on fewer rows",
             action="Query Member State", status="Open (per batch)"),
        dict(id="DI-07", title="Power declared in W instead of kW", dataset="sim_vehicles", rule="R06 range",
             evidence=f"{n('R06')} rows; {r['R06']['lots_blocked']} batches blocked", impact="Regression and power statistics distorted",
             action="/1000 when the result is in range; confirm with Member State", status="Resolved (corrected)"),
        dict(id="DI-08", title="Malformed vehicle identifiers (lower-case prefix)", dataset="sim_vehicles", rule="R01 format",
             evidence=f"{n('R01')} rows; {r['R01']['lots_blocked']} batches blocked", impact="Uniqueness checks can miss duplicates",
             action="Upper-case at staging; ask for the format to be fixed at source", status="Resolved (normalised)"),
        dict(id="DI-09", title="CO2 values ten times too high (typing errors)", dataset="sim_vehicles", rule="R07 range",
             evidence=f"{n('R07')} rows above 500 g/km; {r['R07']['lots_blocked']} batches blocked", impact="Average CO2 biased upwards",
             action="Quarantine; query Member State", status="Mitigated"),
        dict(id="DI-10", title="Declared row count differs from rows received", dataset="sim_submissions", rule="R12 completeness",
             evidence=f"{r['R12']['lots_blocked']} batches", impact="Possible truncated files", action="Query Member State before sign-off", status="Open (per batch)"),
        dict(id="DI-11", title="Reference values imputed or provisional at Eurostat", dataset="estat_road_eqr_carpda", rule="flag check",
             evidence=f"EU27 2023-2025 cells: {flags.get('i', 0)} imputed (i), {flags.get('p', 0)} provisional (p), {flags.get('b', 0)} break (b)",
             impact="Lower confidence in the comparison, not in the submission", action="Show the flag next to every gap", status="Documented"),
    ]
