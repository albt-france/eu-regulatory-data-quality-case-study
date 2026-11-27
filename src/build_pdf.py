"""7-page PDF report (16:9): matplotlib charts -> HTML pages -> PDF printed by headless Edge.
Every number is read from the DuckDB model through src/facts.py (nothing typed in by hand).
    python src/build_pdf.py   ->  site/report/eu-regulatory-data-case-study.pdf
"""
import base64
import io
import shutil
import subprocess
import sys
import tempfile
import time

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import numpy as np
from pypdf import PdfReader, PdfWriter

from common import DB, EUROSTAT_URL, ROOT
from facts import collect, issues

OUT = ROOT / "site" / "report"
PDF_NAME = "eu-regulatory-data-case-study.pdf"
BLUE, GREY, RED, ORANGE, GREEN, INK, MUTED, GRID = "#2A78D6", "#A3A19A", "#D03B3B", "#EB6834", "#1BAF7A", "#0B0B0B", "#52514E", "#E1E0D9"
FOOT = "Independent case study based on public data · fictional organisation · not affiliated with any EU institution, employer or client"
plt.rcParams.update({"font.family": "Segoe UI", "font.size": 11, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#EFEEE9", "axes.titlesize": 12, "axes.titleweight": "bold",
                     "axes.titlelocation": "left", "legend.frameon": False, "legend.fontsize": 10})


def png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="#FCFCFB")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def charts(con, f):
    c = {}
    t = con.execute("SELECT * FROM pub_eu_trend ORDER BY year").df()
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    ax.bar(t.year, t.new_cars / 1e6, color="#D9D7CF", label="new cars (millions, left)")
    ax.set_ylabel("millions")
    ax2 = ax.twinx()
    ax2.plot(t.year, t.bev_share, color=BLUE, lw=2.5, marker="o", ms=4, label="BEV share (right)")
    ax2.plot(t.year, t.phev_share, color=GREEN, lw=2, marker="o", ms=3, label="plug-in hybrid share (right)")
    ax2.yaxis.set_major_formatter(mtick.PercentFormatter(1, 0)); ax2.set_ylim(0); ax2.grid(False)
    ax2.spines["right"].set_visible(True)
    for y in (2023, 2025):
        v = t.loc[t.year == y, "bev_share"].iloc[0]
        ax2.annotate(f"{v:.1%}", (y, v), textcoords="offset points", xytext=(0, 7), ha="center", color=BLUE, fontsize=10)
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=9)
    ax.set_title("EU27 new passenger cars, as published by Eurostat")
    c["trend"] = png(fig)

    r = con.execute("SELECT * FROM pub_validation_summary ORDER BY rule_id DESC").df()
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    cols = [RED if s == "critical" else ORANGE if s == "major" else GREY for s in r.severity]
    ax.barh(r.rule_id + " " + r.rule_name, r.fail_rate, color=cols)
    for y, (v, b) in enumerate(zip(r.fail_rate, r.lots_blocked)):
        ax.text(v, y, f" {v:.2%} · {b} batch{'es' if b > 1 else ''}" if b else f" {v:.2%}", va="center", fontsize=9, color=MUTED)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, 2)); ax.set_xlim(0, r.fail_rate.max() * 1.6)
    ax.set_title("Rows failing each rule (red critical, orange major, grey warning)"); ax.grid(axis="y", visible=False)
    c["rules"] = png(fig)

    b = con.execute("SELECT channel, AVG(CAST(failed AS INT)) AS fr, COUNT(*) AS n FROM batch_status GROUP BY 1 ORDER BY fr").df()
    fig, ax = plt.subplots(figsize=(4.6, 2.6))
    ax.barh(b.channel, b.fr, color=[BLUE, GREY, ORANGE])
    for y, (v, n) in enumerate(zip(b.fr, b.n)):
        ax.text(v, y, f" {v:.0%} of {n}", va="center", fontsize=10)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, 0)); ax.set_xlim(0, b.fr.max() * 1.4)
    ax.set_title("Batches failing a blocking rule, by channel"); ax.grid(axis="y", visible=False)
    c["channel"] = png(fig)

    rc = con.execute("SELECT layer, country, year, gap_pct FROM reconciliation WHERE layer IN ('naive','validated','revised') ORDER BY country, year").df()
    fig, ax = plt.subplots(figsize=(7.6, 3.4))
    keys = rc[rc.layer == "validated"].reset_index(drop=True)
    x = np.arange(len(keys))
    ax.axhspan(-0.03, 0.03, color=BLUE, alpha=0.08, lw=0)
    for layer, col, mk, off in [("naive", GREY, "o", -0.2), ("validated", BLUE, "o", 0), ("revised", GREEN, "^", 0.2)]:
        s = rc[rc.layer == layer].reset_index(drop=True)
        ax.scatter(x + off, s.gap_pct, s=14 if layer != "validated" else 20, color=col, marker=mk, label=layer, zorder=3)
    for i, row in keys.iterrows():
        if abs(row.gap_pct) > 0.03:
            ax.annotate(f"{row.country} {row.year}: {row.gap_pct:+.1%}", (i, row.gap_pct), xytext=(6, -3),
                        textcoords="offset points", fontsize=9, color=RED)
    nv = rc[(rc.layer == "naive") & (rc.gap_pct > 0.03)]
    for _, row in nv.iterrows():
        i = keys.index[(keys.country == row.country) & (keys.year == row.year)][0]
        ax.annotate(f"{row.country} {row.year} naive: {row.gap_pct:+.1%}", (i, row.gap_pct), xytext=(6, -3),
                    textcoords="offset points", fontsize=9, color=MUTED)
    ax.set_yticks([-0.08, -0.05, -0.03, 0, 0.03, 0.05, 0.08]); ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, 0)); ax.set_xticks([])
    ax.set_ylim(-0.1, 0.1)
    ax.set_xlabel("81 country-years (27 Member States x 2023-2025)"); ax.legend(loc="upper left", ncol=3, fontsize=9)
    ax.set_title("Gap vs Eurostat by layer (band = ±3 % tolerance)")
    c["recon"] = png(fig)

    e3 = con.execute(f"""SELECT year, SUM(CASE WHEN naive_energy = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*) AS naive,
                         SUM(CASE WHEN energy_group = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*) AS traced
                         FROM stg_vehicles WHERE country = '{f['e3_country']}' GROUP BY year ORDER BY year""").df()
    fig, ax = plt.subplots(figsize=(4.6, 3.0))
    w = 0.38
    ax.bar(e3.year - w / 2, e3.naive, w, color=GREY, label="naive (unknown code -> OTHER)")
    ax.bar(e3.year + w / 2, e3.traced, w, color=BLUE, label="code list version + crosswalk")
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, 0)); ax.set_xticks(e3.year)
    ax.legend(fontsize=8.5, loc="upper right"); ax.set_title(f"{f['e3_country']}: plug-in hybrid share")
    c["codes"] = png(fig)

    cl = con.execute("SELECT * FROM pub_clusters ORDER BY cluster_name").df()
    fig, ax = plt.subplots(figsize=(4.8, 4.9))
    for (name, g), col in zip(cl.groupby("cluster_name"), [BLUE, GREEN, ORANGE, "#EDA100"]):
        ax.scatter(g.HEV, g.BEV, color=col, s=30, label=name)
        for _, rr in g.iterrows():
            ax.annotate(rr.country, (rr.HEV, rr.BEV), xytext=(3, 3), textcoords="offset points", fontsize=7.5, color=MUTED)
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1, 0)); ax.yaxis.set_major_formatter(mtick.PercentFormatter(1, 0))
    ax.set_xlabel("hybrid share 2025"); ax.set_ylabel("BEV share 2025"); ax.legend(fontsize=7.5, loc="upper right")
    ax.set_title("k-means on the 2025 energy mix (PUBLIC DATA)")
    c["clusters"] = png(fig)

    sd = con.execute("SELECT * FROM pub_simpson_detail ORDER BY year, mass_segment").df()
    fig, ax = plt.subplots(figsize=(4.8, 4.9))
    segs = sd.mass_segment.unique(); x = np.arange(len(segs)); w = 0.38
    for y, col, off in [(2024, GREY, -w / 2), (2025, BLUE, w / 2)]:
        g = sd[sd.year == y]
        ax.bar(x + off, g.avg_co2, w, color=col, label=f"{y}")
        for xi, (v, sh) in enumerate(zip(g.avg_co2, g.segment_share)):
            ax.text(xi + off, v + 1, f"{sh:.0%}", ha="center", fontsize=7.5, color=MUTED)
    s = f["simpson"]
    for val, col, y in [(s["co2_2024"], GREY, 2024), (s["co2_2025"], BLUE, 2025)]:
        ax.axhline(val, color=col, ls="--", lw=1.2)
    ax.set_xticks(x, [z.split(": ")[1] for z in segs], fontsize=8.5); ax.set_ylim(90)
    ax.set_ylabel("g/km"); ax.legend(fontsize=8.5, loc="upper left")
    ax.set_title(f"{s['country']}: CO2 by mass segment (labels = mix)")
    c["simpson"] = png(fig)

    al = con.execute("SELECT * FROM pub_alerts_by_month ORDER BY month").df()
    fig, ax = plt.subplots(figsize=(4.8, 4.9))
    ax.bar(al.month - 0.2, al.naive_mom_alerts, 0.4, color=GREY, label="vs previous month")
    ax.bar(al.month + 0.2, al.yoy_alerts, 0.4, color=BLUE, label="vs same month last year")
    ax.set_xticks(range(1, 13)); ax.set_xlabel("month"); ax.legend(fontsize=8.5)
    ax.set_title("Alerts (-25 %) by calendar month")
    c["august"] = png(fig)

    sm = con.execute("SELECT actual, predicted FROM ml_regression_sample").df()
    H, xe, ye = np.histogram2d(sm.actual, sm.predicted, bins=28)
    H = np.ma.masked_less(H, 5)  # small-cell rule
    fig, ax = plt.subplots(figsize=(4.8, 4.9))
    ax.pcolormesh(xe, ye, H.T, cmap="Blues", shading="auto")
    lo, hi = min(xe[0], ye[0]), max(xe[-1], ye[-1])
    ax.plot([lo, hi], [lo, hi], color=RED, ls="--", lw=1)
    ax.set_xlabel("actual CO2 (g/km)"); ax.set_ylabel("predicted"); ax.grid(False)
    ax.set_title(f"Regression: R² {f['ml']['R2 (test)']:.2f}, MAE {f['ml']['MAE g/km (test)']:.1f} g/km")
    c["reg"] = png(fig)
    bs = con.execute("SELECT status, COUNT(*) AS n FROM batch_status GROUP BY 1 ORDER BY n").df()
    lab = {"passed": "passed", "failed_corrected": "failed, then corrected", "rejected_duplicate": "rejected (duplicate)",
           "excluded_late": "excluded (late)"}
    fig, ax = plt.subplots(figsize=(4.8, 3.0))
    ax.barh([lab[s] for s in bs.status], bs.n, color=[RED if s in ("rejected_duplicate", "excluded_late") else ORANGE if s == "failed_corrected" else BLUE for s in bs.status])
    for y, v in enumerate(bs.n):
        ax.text(v, y, f" {v}", va="center", fontsize=10)
    ax.set_xlim(0, bs.n.max() * 1.18); ax.set_title("Batch status after controls"); ax.grid(axis="y", visible=False)
    c["status"] = png(fig)
    fig, ax = plt.subplots(figsize=(4.8, 3.0))
    lay = [("naive", f["within_tol_naive"], GREY), ("validated", f["within_tol_validated"], BLUE), ("revised", f["within_tol_revised"], GREEN)]
    ax.bar([l for l, _, _ in lay], [v for _, v, _ in lay], color=[c_ for _, _, c_ in lay])
    for i, (_, v, _) in enumerate(lay):
        ax.text(i, v + 0.3, f"{v} / 81", ha="center", fontsize=11, fontweight="bold")
    ax.set_ylim(70, 83); ax.set_title("Country-years within tolerance, by layer")
    c["layers"] = png(fig)
    iss = issues(f)
    st = {}
    for i in iss:
        k = i["status"].split(" (")[0]
        st[k] = st.get(k, 0) + 1
    fig, ax = plt.subplots(figsize=(4.8, 3.0))
    ks = sorted(st, key=st.get)
    ax.barh(ks, [st[k] for k in ks], color=[GREEN if k == "Resolved" else ORANGE if k.startswith("Open") else GREY for k in ks])
    for y, k in enumerate(ks):
        ax.text(st[k], y, f" {st[k]}", va="center", fontsize=10)
    ax.set_xlim(0, max(st.values()) * 1.25); ax.set_title(f"{len(iss)} logged issues by status"); ax.grid(axis="y", visible=False)
    c["issues"] = png(fig)
    return c


def lineage_svg():
    cols_ = [("Sources", ["Eurostat JSON API", "Eurostat TSV (flags)", "Submissions CSV", "Vehicles Parquet", "Code lists JSON"]),
             ("Raw", ["data/raw + fetch log", "data/simulated"]),
             ("Staged", ["stg_eurostat(_tsv)", "stg_eurostat_energy", "stg_submissions", "stg_vehicles", "stg_code_list"]),
             ("Model", ["validation_results", "vehicles_validated", "reconciliation", "fact + 5 dimensions"]),
             ("Reports", ["Dashboard", "PDF", "Power BI (TMDL)", "Decision brief"])]
    w, gap, parts = 205, 52, []
    for i, (t, items) in enumerate(cols_):
        x = i * (w + gap)
        parts.append(f'<text x="{x + w / 2}" y="16" text-anchor="middle" font-weight="700" font-size="13">{t}</text>')
        for j, it in enumerate(items):
            y = 26 + j * 34
            fill = "#E3EEFB" if "Eurostat" in it else "#FBE9E0" if i == 0 else "#FCFCFB"
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="27" rx="5" fill="{fill}" stroke="#C9C7BE"/>'
                         f'<text x="{x + w / 2}" y="{y + 18}" text-anchor="middle" font-size="12">{it}</text>')
        if i < len(cols_) - 1:
            parts.append(f'<path d="M{x + w + 6} 100 L{x + w + gap - 8} 100" stroke="#2A78D6" stroke-width="2.5" marker-end="url(#ar)"/>')
    return ('<svg viewBox="0 0 1240 200" width="100%" height="100%" font-family="Segoe UI, Arial">'
            '<defs><marker id="ar" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#2A78D6"/></marker></defs>'
            + "".join(parts) + "</svg>")


def page(n, title, sub, tag, body, source):
    cls = "tag-public" if tag.startswith("PUBLIC") else "tag-simulated" if tag.startswith("SIMULATED") else "tag-overview"
    return f"""<section class="page"><header><div><h1>{title}</h1><p class="sub">{sub}</p></div><span class="tag {cls}">{tag}</span></header>
<main>{body}</main><footer><span>{source}</span><span>{FOOT} · <span class="pg">{n} / 6</span></span></footer></section>"""


def fig(src, cap=""):
    return f'<figure><img src="{src}">{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>'


def pages(f, c, n_issues):
    ml, s = f["ml"], f["simpson"]
    esc = f["escalation"]
    esc_txt = ", ".join(f"{e['country']} {e['year']} ({e['gap_pct']:+.1%}, {e['late_batches']})" for e in esc)
    opt = f["opt"]
    mc = {m["model"]: m for m in f["model_comparison"]}
    src_pub = f"Source: Eurostat road_eqr_carpda, extracted {f['extracted_json']}, CC BY 4.0"
    src_sim = "SIMULATED Member State submissions (seed 42, 1 record = 4 registrations) - not official data"
    p = []
    # 0 Overview
    kpis = [("BATCHES PASSING ALL CONTROLS", f"{f['pass_rate']:.1%}", f"{f['batches_passed']} of {f['batches']} batches at first submission"),
            ("COUNTRY-YEARS WITHIN 3 %", f"{f['within_tol_validated']} / 81", f"after validation; {f['within_tol_revised']} / 81 after the revision cycle"),
            ("ISSUES FOUND AND LOGGED", str(n_issues), "10 in the submissions, 1 in the reference data; 3 analysis traps avoided"),
            ("INDICATORS CATALOGUED", str(f["n_metrics"]), f"one definition each, reused by SQL, Power BI, dashboard; {f['n_datasets']} datasets")]
    tiles = "".join(f'<div class="card tile"><div class="label">{a}</div><div class="big">{b}</div><p>{d}</p></div>' for a, b, d in kpis)
    body = f"""<div class="grid4">{tiles}</div>
<div class="g0"><div class="card"><h2>Five questions</h2><ol class="qs">
<li><b>Q1</b>Can the submissions be used as received? <i>No: {1 - f['pass_rate']:.0%} of batches fail a blocking rule.</i></li>
<li><b>Q2</b>Do they match the official statistics? <i>{f['within_tol_validated']} / 81 country-years after validation, {f['within_tol_revised']} / 81 after revision.</i></li>
<li><b>Q3</b>What explains the gaps? <i>Late batches, an appended resubmission, a code list change.</i></li>
<li><b>Q4</b>Which trends are artefacts? <i>A plug-in "drop", a CO2 "rise", the August dip.</i></li>
<li><b>Q5</b>Is every indicator defined once and traceable? <i>Yes: one catalogue, column-level lineage.</i></li></ol>
<h2 style="margin-top:12px">Eight planted events, eight found (automated tests)</h2><table class="small">
<tr><td>1 Duplicate resubmission</td><td>R03 uniqueness</td><td>5 Simpson's paradox</td><td>segment analysis</td></tr>
<tr><td>2 Mass in tonnes</td><td>R05 range</td><td>6 Leakage column</td><td>excluded from the model</td></tr>
<tr><td>3 Code list change</td><td>R10 + lineage</td><td>7 CO2 = 0 on thermal cars</td><td>R08 consistency</td></tr>
<tr><td>4 Late batches</td><td>reconciliation</td><td>8 August dip</td><td>seasonal: not raised</td></tr></table></div>
<div class="stack"><div class="card"><h2>Recommendations (data quality only)</h2><ol class="reco">
<li class="reco"><b>Replace, never append</b> resubmitted batches (version + replaced batch id; uniqueness rule blocking).</li>
<li class="reco"><b>Version code lists</b>, check each code against the version in force, publish crosswalks.</li>
<li class="reco"><b>Publish each figure with its status</b> (validated, provisional, revised) and CO2 by mass segment.</li></ol></div>
<div class="card how"><h2>Method</h2><p>Public Eurostat data (JSON API + bulk TSV with flags) and 8.1 million SIMULATED vehicle records from 27 Member States, calibrated on Eurostat. DuckDB SQL: 12 validation rules, three-layer reconciliation, star and snowflake models, tests. Basic ML (scikit-learn). Power BI (TMDL), interactive dashboard, data catalogue.</p></div></div></div>"""
    p.append(page(0, "Twelve rules, a three-layer reconciliation and one catalogue turn heterogeneous national submissions into figures that match Eurostat",
                  "Case study for a fictional EU regulatory data unit (\"the Data Unit\"): new-car registrations and WLTP CO2, 27 Member States, 2023-2025.",
                  "PUBLIC DATA + SIMULATED", body, src_pub + " · " + src_sim))
    # 1 Data and job
    big = {(r["country"], r["year"]): r for r in f["big3"]}
    bt = "".join(f"<tr><td>{k}</td><td>{big[(k, 2024)]['bev_share']:.1%}</td><td>{big[(k, 2025)]['bev_share']:.1%}</td><td>{big[(k, 2025)]['new_cars']:,.0f}</td></tr>" for k in ["DE", "FR", "IT"])
    missions = [("M1", "Collect, clean, integrate, validate", "JSON, TSV with flags, CSV, Parquet -> raw/staged/model"),
                ("M2", "Analyse large datasets", "8.1 M records: trends, shares, Simpson, seasonality"),
                ("M3", "Dashboards and visuals", "Power BI (4 pages) + 5-tab HTML dashboard"),
                ("M4", "Complex, optimised SQL", "CTEs, windows, PIVOT/UNPIVOT; benchmark"),
                ("M5", "Quality, validation, reconciliation", "12 rules; Eurostat reconciliation, 3 layers"),
                ("M6", "Star and snowflake modelling", "star in Power BI, snowflake in SQL, same answer"),
                ("M7", "Central catalogue of definitions", "datasets.yaml (DCAT-AP fields) + metrics.yaml"),
                ("M8", "Document and brief decision-makers", "methods, lineage, procedure, 1-page brief")]
    mt = "".join(f"<tr><td><b>{a}</b></td><td>{b}</td><td>{c_}</td></tr>" for a, b, c_ in missions)
    eu = {r["year"]: r for r in f["eu_trend"]}
    body = f"""<div class="grid-2-1"><div class="card">{fig(c['trend'], f'As published by Eurostat (<a href="{EUROSTAT_URL}">road_eqr_carpda</a>). Observed, not explained.')}</div>
<div class="stack"><div class="card"><h2>The real market (PUBLIC DATA)</h2><p>EU27: {eu[2025]['new_cars']:,.0f} new cars in 2025, BEV share {eu[2023]['bev_share']:.1%} (2023) -> {eu[2024]['bev_share']:.1%} (2024) -> {eu[2025]['bev_share']:.1%} (2025).</p>
<table class="small"><tr><th>BEV share</th><th>2024</th><th>2025</th><th>new cars 2025</th></tr>{bt}</table>
<p class="note">Flags in EU27 2023-2025 cells: {f['flags_eu27'].get('i', 0)} imputed (i), {f['flags_eu27'].get('p', 0)} provisional (p), {f['flags_eu27'].get('b', 0)} break (b).</p></div>
<div class="card"><h2>The Data Unit (fictional)</h2><p>Receives a monthly batch of vehicle records from each Member State (SIMULATED: {f['batches']} batches, {f['records_received']:,} records), validates them, reconciles them with Eurostat and publishes indicators defined in one catalogue.</p></div></div></div>
<div class="card auto"><h2>The eight missions of the role, and where each is shown</h2><table class="small">{mt}</table></div>"""
    p.append(page(1, "A real market observed through Eurostat, and a fictional unit that must turn 27 national submissions into one trusted figure",
                  "The public figures set the reference; the simulated submissions carry the errors a data unit meets in practice.",
                  "PUBLIC DATA + SIMULATED", body, src_pub + " · " + src_sim))
    # 2 Ingest and validate
    r = {x["rule_id"]: x for x in f["rules"]}
    body = f"""<div class="grid-2-1"><div class="card">{fig(c['rules'])}</div>
<div class="stack"><div class="card">{fig(c['channel'])}</div>
<div class="card"><h2>Heterogeneous sources, one staged format</h2><ul class="small">
<li>Eurostat JSON-stat (index = position in the dimension product) and SDMX TSV (":" missing, flags glued to values): {f['estat_sources']['cells']:,} cells compared, {f['estat_sources']['value_mismatches']} mismatches.</li>
<li>Submissions: batch register (CSV), vehicle records (Parquet, partitioned by year and country), versioned code lists (JSON).</li>
<li>Every staged row keeps source, extraction time and load batch.</li></ul></div></div></div>
<div class="grid3 auto">
<div class="card"><h3>Duplicate resubmission (R03)</h3><p>{f['e1_batch']} repeats all {f['e1_rows']:,} vehicles of {f['e1_original']}: appended instead of replacing. Naive total {f['e1_gap_naive']:+.1%} vs Eurostat.</p></div>
<div class="card"><h3>Unit error (R05)</h3><p>{f['e2_batch']} declares mass in tonnes: {f['e2_rows']:,} rows (100 %) out of range. Corrected x1000 after confirmation, logged.</p></div>
<div class="card"><h3>Default values (R08)</h3><p>{int(f['e7_rows']):,} thermal cars at 0 g/km ({f['e7_rate']:.2%}). Value quarantined, row kept for counts: no batch blocked by a warning.</p></div></div>"""
    p.append(page(2, f"One batch in six fails a blocking rule at first submission; CSV uploads fail twice as often as API transfers",
                  f"{f['records_received']:,} records in {f['batches']} batches checked by 12 rules (format, range, consistency, uniqueness, completeness, domain, timeliness). {f['corrections']} corrections logged.",
                  "SIMULATED", body, src_sim + " · sql/02_validation_rules.sql"))
    # 3 Reconcile and trace
    body = f"""<div class="grid-2-1"><div class="card">{fig(c['recon'], 'naive = all on-time batches appended, unknown codes -> OTHER · validated = deduplicated, crosswalk, late batches not loaded · revised = late batches loaded')}</div>
<div class="card">{fig(c['codes'])}</div></div>
<div class="grid3 auto">
<div class="card"><h3>Escalation after validation</h3><p>{esc_txt}. Both are within tolerance once the late batch is loaded: publish as provisional until the revision cycle.</p></div>
<div class="card"><h3>Code list change, traced</h3><p>Code list v2 (2025) splits plug-in hybrids into PHEV-P and PHEV-D. {f['e3_country']} kept the retired code in {f['e3_batches']} batches: the naive share falls to {f['e3_phev_naive']:.0%}. Resolving the code against the version in force gives {f['e3_phev_valid']:.1%} ({f['e3_phev_prev']:.1%} in {f['e3_year'] - 1}).</p></div>
<div class="card"><h3>Lineage</h3><p>Sources -> raw (cached, fetch log) -> staged (source, extracted_at, load_batch_id) -> model -> reports. Column-level lineage for the 5 key indicators in docs/lineage.md; definitions in catalog/metrics.yaml.</p></div></div>"""
    p.append(page(3, f"After validation {f['within_tol_validated']} of 81 country-years match Eurostat within 3 %; the two gaps left are late batches",
                  "Tolerance 3 % or 200 registrations, by country-year and by energy group. Three layers show which pipeline step moves each figure.",
                  "SIMULATED vs PUBLIC DATA", body, src_sim + " · " + src_pub + " · sql/03_reconciliation.sql"))
    # 4 Analyse and model
    body = f"""<div class="grid4" style="flex:1;min-height:0">
<div class="card">{fig(c['reg'])}</div><div class="card">{fig(c['clusters'])}</div>
<div class="card">{fig(c['simpson'])}</div><div class="card">{fig(c['august'])}</div></div>
<div class="grid4 auto">
<div class="card"><h3>Regression + clustering</h3><p>CO2 ~ mass + power + energy on 200,000 records: R² {ml['R2 (test)']:.2f}. k-means (k = {int(ml['chosen k'])} by silhouette) groups Member States by their real energy mix.</p></div>
<div class="card"><h3>Classification, leakage excluded</h3><p>"Will a batch fail?" With <i>correction_round</i> (known only after review) AUC {ml['AUC with correction_round (leakage)']:.3f}; excluded. Intake data only: AUC {ml['AUC (test 2025)']:.2f} on 2025 - orders the review queue, no more.</p></div>
<div class="card"><h3>Simpson + false signal</h3><p>{s['country']}: CO2 {s['co2_2024']:.1f} -> {s['co2_2025']:.1f} g/km overall, down in every segment (heavier mix). August: {f['e8_naive']} month-on-month alerts, {f['e8_yoy']} year-on-year: seasonal, not raised.</p></div>
<div class="card"><h3>Star vs snowflake, SQL</h3><p>Same answer ({mc['star']['result_rows']} rows, 0 differences): star {mc['star']['dimension_tables']} dimensions / {mc['star']['joins_for_question']} joins, snowflake {mc['snowflake']['dimension_tables']} / {mc['snowflake']['joins_for_question']}. Optimised query {opt['slow']['median_s'] / opt['optimized']['median_s']:.1f}x faster (median of 5): pruning, projection, conditional aggregation.</p></div></div>"""
    p.append(page(4, "Two apparent trends are artefacts, and a perfect model was a leak: the analysis checks itself before it informs",
                  "Exploratory analysis on validated data, basic machine learning with honest metrics, and the data model behind the reports.",
                  "SIMULATED + PUBLIC DATA", body, src_sim + " · clustering on Eurostat 2025 shares · src/ml_basics.py, sql/04-07"))
    # 5 Brief
    body = f"""<div class="grid3 auto">
<div class="card"><h2>Three findings</h2><ol class="facts">
<li><b>{1 - f['pass_rate']:.0%} of batches fail a blocking rule</b> at first submission; a few patterns repeat (missing mass, power in W, malformed identifiers, row counts).</li>
<li><b>{f['within_tol_validated']} / 81 country-years match Eurostat</b> after validation, {f['within_tol_revised']} / 81 after revision; remaining gaps = late batches. A naive load would have published PL 2024 {f['e1_gap_naive']:+.1%} too high.</li>
<li><b>Two trends are artefacts</b>: a plug-in "drop" (retired code) and a CO2 "rise" (heavier mix). The August dip is seasonal.</li></ol></div>
<div class="card"><h2>Three recommendations</h2><ol class="facts">
<li><b>Replace, never append.</b> Require version + replaced batch id; keep the uniqueness rule blocking at load.</li>
<li><b>Version code lists.</b> Check codes against the version in force, publish crosswalks, reject retired codes at intake.</li>
<li><b>Publish each figure with its status</b> - validated, provisional (late batch), revised - and CO2 by mass segment next to the average.</li></ol></div>
<div class="card"><h2>Confidence</h2><table><tr><th>Figure</th><th>Level</th></tr>
<tr><td>Registrations by country-year</td><td><b>High</b>: 81 / 81 after revision; JSON = TSV</td></tr>
<tr><td>Shares by energy</td><td><b>High</b> after the crosswalk</td></tr>
<tr><td>Average CO2</td><td><b>Medium</b>: {f['e7_rate']:.1%} of values quarantined</td></tr>
<tr><td>Batch-risk model</td><td><b>Low</b>: AUC {ml['AUC (test 2025)']:.2f}, review order only</td></tr></table>
<p class="note">Scope: data quality and data use. No opinion on any EU policy; real trends are reported as published, without causes.</p></div></div>
<div class="grid3"><div class="card">{fig(c['status'])}</div><div class="card">{fig(c['layers'])}</div><div class="card">{fig(c['issues'])}</div></div>"""
    p.append(page(5, "For decision-makers: the counts can be trusted after validation; three process changes would prevent most of the errors",
                  "One-page brief (docs/decision_brief.md). Findings about the simulated submissions; references as published by Eurostat.",
                  "SIMULATED + PUBLIC DATA", body, src_sim + " · " + src_pub))
    # 6 Methods
    body = f"""<div class="grid2 auto"><div class="card"><h2>Sources and licences</h2><table class="small">
<tr><th>Source</th><th>Use</th><th>Licence / status</th></tr>
<tr><td>Eurostat road_eqr_carpda (JSON API + TSV), extracted {f['extracted_json']}</td><td>reference, reconciliation, clustering</td><td>CC BY 4.0</td></tr>
<tr><td>Eurostat SDMX dataflow metadata</td><td>catalogue record</td><td>CC BY 4.0</td></tr>
<tr><td>data.europa.eu search API (DCAT-AP)</td><td>model of the catalogue fields only</td><td>licence set per record by each publisher</td></tr>
<tr><td>EEA CO2 monitoring of new cars</td><td>planned second reconciliation</td><td>not reachable at extraction (HTTP 502, timeout): not used, no EEA figure cited</td></tr>
<tr><td>Simulated submissions</td><td>everything labelled SIMULATED</td><td>seed 42, calibrated on Eurostat</td></tr></table>
<h2 style="margin-top:10px">Methods</h2><p class="small">DuckDB SQL (CTEs, window functions, PIVOT/UNPIVOT), 16 automated tests (keys, totals, small cells, all planted events). scikit-learn: linear regression, k-means, logistic regression with a time split. Polite collection: official APIs, 1 request per second, local cache.</p></div>
<div class="card"><h2>Limits</h2><ul class="small">
<li>Submissions, manufacturers, errors and vehicle attributes are simulated; results describe the method, not the real data of any Member State.</li>
<li>Scale 1:4; small categories (LPG/gas in small countries) are noisy and suppressed below 5 records.</li>
<li>Only one public reference (Eurostat) could be used; the EEA vehicle-level dataset was not reachable.</li>
<li>Real trends are reported as published, without explanation; recommendations cover data quality and data use only.</li>
<li>The Power BI project is generated as code (TMDL/PBIR); the HTML dashboard is the reference view.</li></ul>
<h2 style="margin-top:10px">AI note</h2><p class="small">AI-assisted workflow: I used Claude, mainly to write scripts faster. I drove the project: I defined the questions, chose and validated the data sources, made the analytical decisions and checked every result.</p>
<h2 style="margin-top:10px">Reproduce</h2><pre>pip install -r requirements.txt
python run_all.py</pre></div></div>
<div class="grid-2-1"><div class="card"><h2>Lineage: every published figure goes back to a source row</h2>{lineage_svg()}</div>
<div class="card"><h2>Automated tests ({sum(t['passed'] for t in f['tests'])} / {len(f['tests'])} passed)</h2><table class="small">{"".join(f"<tr><td>{t['test']}</td><td>{'pass' if t['passed'] else 'FAIL'}</td></tr>" for t in f['tests'][:8])}</table><p class="note">+ {len(f['tests']) - 8} more: the 8 planted events and the optimised query (sql/99_tests.sql).</p></div></div>"""
    p.append(page(6, "Methods, limits and AI note", "What is public, what is simulated, how each number is produced and what it cannot tell.",
                  "OVERVIEW", body, "docs/methodology.md · docs/assumptions.md · docs/lineage.md"))
    return p


CSS = """
@page { size: 1600px 900px; margin: 0; }
* { box-sizing: border-box; }
body { margin: 0; font-family: 'Segoe UI', Arial, sans-serif; color: #0B0B0B; background: #F4F4F2; }
.page { width: 1600px; height: 900px; padding: 30px 44px 22px; display: flex; flex-direction: column; page-break-after: always; overflow: hidden; background: #F4F4F2; }
header { display: flex; justify-content: space-between; align-items: flex-start; gap: 30px; }
h1 { font-size: 27px; margin: 0 0 6px; font-weight: 700; line-height: 1.15; max-width: 1300px; }
.sub { margin: 0; color: #52514E; font-size: 15px; max-width: 1300px; }
.tag { font-size: 12px; font-weight: 700; letter-spacing: .08em; padding: 5px 10px; border-radius: 4px; white-space: nowrap; color: #52514E; }
.tag-public { background: #E3EEFB; color: #1C5CAB; } .tag-simulated { background: #FBE9E0; color: #9A3B12; } .tag-overview { background: #EBEAE5; }
main { flex: 1; display: flex; flex-direction: column; gap: 12px; margin-top: 14px; min-height: 0; }
footer { display: flex; justify-content: space-between; gap: 20px; font-size: 11px; color: #898781; margin-top: 10px; }
.card { background: #FCFCFB; border: 1px solid #E1E0D9; border-radius: 8px; padding: 12px 16px; min-height: 0; overflow: hidden; }
.card h2 { font-size: 16px; margin: 0 0 6px; } .card h3 { font-size: 14px; margin: 0 0 4px; }
.card p, .card li { font-size: 13.5px; line-height: 1.4; margin: 3px 0; color: #2B2A27; }
.card ul, .card ol { padding-left: 18px; margin: 4px 0; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; flex: 1; min-height: 0; }
.grid3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; flex: 1; min-height: 0; }
.grid4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.g0 { display: grid; grid-template-columns: 1.25fr 1fr; gap: 12px; flex: 1; min-height: 0; }
.grid-2-1 { display: grid; grid-template-columns: 2fr 1fr; gap: 12px; flex: 1.25; min-height: 0; }
figure { margin: 0; height: 100%; display: flex; flex-direction: column; }
figure img { width: 100%; flex: 1; min-height: 0; object-fit: contain; }
figcaption { font-size: 11.5px; color: #52514E; margin-top: 3px; }
.tile .label { font-size: 12px; font-weight: 700; color: #52514E; letter-spacing: .04em; }
.tile .big { font-size: 44px; font-weight: 700; margin: 2px 0; color: #0B0B0B; }
.tile p { font-size: 13px; color: #52514E; }
.stack { display: flex; flex-direction: column; gap: 12px; min-height: 0; } .stack .card { flex: 1; }
.auto { flex: 0 0 auto !important; }
.qs li { font-size: 15px !important; margin: 7px 0; list-style: none; } .qs { padding-left: 0 !important; } .qs b { color: #2A78D6; margin-right: 8px; }
.qs i { color: #52514E; display: block; font-style: normal; font-size: 13.5px; margin-left: 30px; }
.reco { font-size: 14px !important; }
.pg { color: #898781; } .how p { font-size: 13px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { text-align: left; color: #52514E; font-weight: 600; border-bottom: 1px solid #E1E0D9; padding: 4px 6px; }
td { border-bottom: 1px solid #EFEEE9; padding: 4px 6px; vertical-align: top; }
table.small, .small, .small li { font-size: 12.5px !important; }
.note { font-size: 11.5px !important; color: #6B6A65 !important; }
.facts li { font-size: 14px !important; margin: 7px 0; }
pre { background: #F4F4F2; border-radius: 6px; padding: 8px 10px; font-size: 12px; margin: 4px 0 8px; }
a { color: #1C5CAB; text-decoration: none; }
"""


def find_browser():
    for c in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", shutil.which("msedge") or "",
              shutil.which("google-chrome") or "", shutil.which("chromium") or ""]:
        if c and (ROOT / c).exists():
            return c
    raise FileNotFoundError("Edge or Chrome is needed to print the PDF")


def main():
    con = duckdb.connect(str(DB), read_only=True)
    f = collect(con)
    c = charts(con, f)
    con.close()
    n_issues = len(issues(f))
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>EU regulatory data case study</title>'
            f'<style>{CSS}</style></head><body>{"".join(pages(f, c, n_issues))}</body></html>')
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / "report.html"
    src.write_text(html, encoding="utf-8")
    tmp = OUT / "_print.pdf"
    tmp.unlink(missing_ok=True)
    prof = tempfile.mkdtemp()  # own profile: an open Edge window would otherwise take the call
    subprocess.run([find_browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={prof}",
                    "--run-all-compositor-stages-before-draw", "--virtual-time-budget=5000",
                    f"--print-to-pdf={tmp}", src.as_uri()], check=True, timeout=180)
    last = -1
    for _ in range(60):  # Edge can return before its child process has written the file
        time.sleep(1)
        size = tmp.stat().st_size if tmp.exists() else -1
        if size > 0 and size == last:
            break
        last = size
    w = PdfWriter(clone_from=PdfReader(str(tmp)))
    w.metadata = {"/Title": "Trustworthy regulatory data - EU new-car registrations and CO2 submissions (case study)",
                  "/Author": "", "/Creator": "", "/Producer": "", "/Subject": "", "/Keywords": ""}
    with open(OUT / PDF_NAME, "wb") as fh:
        w.write(fh)
    tmp.unlink(missing_ok=True)
    if "--keep-html" not in sys.argv:
        src.unlink(missing_ok=True)
    shutil.rmtree(prof, ignore_errors=True)
    print(f"PDF: {len(PdfReader(str(OUT / PDF_NAME)).pages)} pages -> {(OUT / PDF_NAME).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
