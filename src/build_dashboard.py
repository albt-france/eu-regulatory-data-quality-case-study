"""Self-contained interactive dashboard (one HTML file, Plotly embedded, works offline):
site/dashboard/index.html. Five tabs: EU trends (PUBLIC DATA), Validation, Reconciliation, Analysis & ML,
Catalogue & lineage. Indicator names and definitions are read from catalog/metrics.yaml.
    python src/build_dashboard.py
"""
import html
import json

import duckdb
import numpy as np
import plotly.graph_objects as go
import yaml
from plotly.offline import get_plotlyjs

from common import DB, EUROSTAT_URL, ROOT
from facts import collect

OUT = ROOT / "site" / "dashboard" / "index.html"
BLUE, GREY, RED, ORANGE, INK, MUTED, GRID = "#2A78D6", "#A3A19A", "#D03B3B", "#EB6834", "#0B0B0B", "#52514E", "#E1E0D9"
ENERGY_COL = {"PETROL": "#EB6834", "DIESEL": "#52514E", "HEV": "#EDA100", "PHEV": "#1BAF7A", "BEV": "#2A78D6", "OTHER": "#A3A19A"}
FOOT = "Independent case study based on public data · fictional organisation · not affiliated with any EU institution, employer or client"


def style(fig, h=360, legend=True):
    fig.update_layout(height=h, margin=dict(l=50, r=20, t=60, b=40), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", font=dict(family="Segoe UI, Arial", size=12, color=INK),
                      showlegend=legend, legend=dict(orientation="h", y=-0.18), title=dict(font=dict(size=14)))
    fig.update_xaxes(gridcolor=GRID, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, linecolor=GRID, zerolinecolor=GRID)
    return fig


def fj(fig):
    return json.loads(fig.to_json())


def figures(con, f):
    figs = {}
    # ---------------- 1 EU trends (PUBLIC DATA)
    t = con.execute("SELECT * FROM pub_eu_trend ORDER BY year").df()
    fig = go.Figure()
    fig.add_bar(x=t.year, y=t.new_cars / 1e6, name="New cars (millions)", marker_color=GREY, yaxis="y")
    fig.add_scatter(x=t.year, y=t.bev_share, name="BEV share", mode="lines+markers", line=dict(color=BLUE, width=3), yaxis="y2")
    fig.update_layout(title="EU27 new cars and BEV share, 2013-2025",
                      yaxis=dict(title="millions", rangemode="tozero"), yaxis2=dict(title="BEV share", overlaying="y", side="right",
                                                                 tickformat=".0%", showgrid=False, rangemode="tozero"))
    figs["trend"] = fj(style(fig).update_layout(margin=dict(r=70)))
    c = con.execute("SELECT country, new_cars, bev_share, COALESCE(flags, '') AS flags FROM pub_country_public "
                    "WHERE year = 2025 ORDER BY bev_share").df()
    fig = go.Figure(go.Bar(x=c.bev_share, y=c.country, orientation="h", marker_color=BLUE,
                           text=[f"{s:.1%} {fl}".strip() for s, fl in zip(c.bev_share, c["flags"])], textposition="outside",
                           customdata=c.new_cars, hovertemplate="%{y}: %{x:.1%} of %{customdata:,} new cars<extra></extra>"))
    fig.update_layout(title="BEV share of new cars, 2025 (letters = Eurostat flags)",
                      xaxis=dict(tickformat=".0%"))
    figs["country"] = fj(style(fig, 620, False))
    # ---------------- 2 Validation (SIMULATED)
    r = con.execute("SELECT * FROM pub_validation_summary ORDER BY rule_id").df()
    fig = go.Figure()
    fig.add_bar(x=r.rule_id + " " + r.rule_name, y=r.fail_rate, name="rows failed / rows checked",
                marker_color=[RED if s == "critical" else ORANGE if s == "major" else GREY for s in r.severity],
                customdata=np.stack([r.rows_failed, r.lots_blocked, r.severity], axis=1),
                hovertemplate="%{x}<br>%{y:.3%} of rows (%{customdata[0]:,} rows)<br>%{customdata[1]} batches blocked"
                              "<br>severity: %{customdata[2]}<extra></extra>")
    fig.update_layout(title="Failure rate by rule<br><sup>red critical · orange major · grey warning</sup>", yaxis=dict(tickformat=".2%"))
    figs["rules"] = fj(style(fig, 380, False))
    b = con.execute("SELECT year, channel, COUNT(*) AS batches, AVG(CAST(failed AS INT)) AS fail_rate FROM batch_status "
                    "GROUP BY ALL ORDER BY channel, year").df()
    fig = go.Figure()
    for ch, col in zip(["API", "PORTAL_XML", "CSV_UPLOAD"], [BLUE, GREY, ORANGE]):
        s = b[b.channel == ch]
        fig.add_bar(x=s.year.astype(str), y=s.fail_rate, name=ch, marker_color=col, customdata=s.batches,
                    hovertemplate=ch + " %{x}: %{y:.0%} of %{customdata} batches<extra></extra>")
    fig.update_layout(title="Batches failing a blocking rule, by channel", yaxis=dict(tickformat=".0%"))
    figs["channels"] = fj(style(fig, 380))
    # ---------------- 3 Reconciliation
    rc = con.execute("SELECT layer, country || '-' || year AS cy, gap_pct, status FROM reconciliation ORDER BY country, year").df()
    fig = go.Figure()
    for layer, col in [("naive", GREY), ("validated", BLUE), ("revised", "#1BAF7A")]:
        s = rc[rc.layer == layer]
        fig.add_scatter(x=s.cy, y=s.gap_pct, mode="markers", name=layer, marker=dict(color=col, size=8),
                        hovertemplate="%{x} (" + layer + "): %{y:.2%}<extra></extra>")
    fig.add_hrect(y0=-0.03, y1=0.03, fillcolor=BLUE, opacity=0.07, line_width=0)
    fig.update_layout(title="Gap vs Eurostat by country-year and layer (band = ±3 %)",
                      yaxis=dict(tickformat=".0%"), xaxis=dict(tickangle=-90, tickfont=dict(size=9)))
    figs["recon"] = fj(style(fig, 440))
    e3 = con.execute(f"""SELECT year, SUM(CASE WHEN naive_energy = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*) AS naive,
                         SUM(CASE WHEN energy_group = 'PHEV' THEN 1 ELSE 0 END) / COUNT(*) AS traced
                         FROM stg_vehicles WHERE country = '{f['e3_country']}' GROUP BY year ORDER BY year""").df()
    fig = go.Figure()
    fig.add_bar(x=e3.year.astype(str), y=e3.naive, name="naive mapping (unknown code -> OTHER)", marker_color=GREY)
    fig.add_bar(x=e3.year.astype(str), y=e3.traced, name="with code-list lineage + crosswalk", marker_color=BLUE)
    fig.update_layout(title=f"{f['e3_country']}: plug-in hybrid share<br><sup>a code list change, not a market change</sup>",
                      yaxis=dict(tickformat=".0%"))
    figs["codes"] = fj(style(fig, 380))
    # ---------------- 4 Analysis & ML
    s = con.execute("SELECT actual, predicted FROM ml_regression_sample").df()
    H, xe, ye = np.histogram2d(s.actual, s.predicted, bins=30)
    H = np.where(H < 5, np.nan, H)  # small-cell rule: bins with fewer than 5 records are not shown
    fig = go.Figure(go.Heatmap(z=H.T, x=(xe[:-1] + xe[1:]) / 2, y=(ye[:-1] + ye[1:]) / 2, colorscale="Blues",
                               colorbar=dict(title="records"), hovertemplate="actual %{x:.0f}, predicted %{y:.0f}: %{z}<extra></extra>"))
    lo, hi = float(min(xe[0], ye[0])), float(max(xe[-1], ye[-1]))
    fig.add_scatter(x=[lo, hi], y=[lo, hi], mode="lines", line=dict(color=RED, dash="dash"), name="perfect fit")
    fig.update_layout(title=f"CO2 ~ mass + power + energy<br><sup>R² {f['ml']['R2 (test)']:.2f}, MAE {f['ml']['MAE g/km (test)']:.1f} g/km on the test set; bins under 5 records hidden</sup>",
                      xaxis=dict(title="actual WLTP CO2 (g/km)"), yaxis=dict(title="predicted"))
    figs["reg"] = fj(style(fig, 400, False))
    cl = con.execute("SELECT * FROM pub_clusters").df()
    fig = go.Figure()
    for i, (name, g) in enumerate(cl.groupby("cluster_name")):
        fig.add_scatter(x=g.HEV, y=g.BEV, mode="markers+text", text=g.country, textposition="top center", name=name,
                        marker=dict(size=11, color=[BLUE, "#1BAF7A", ORANGE, "#EDA100", GREY][i]))
    fig.update_layout(title="k-means groups on the 2025 energy mix<br><sup>PUBLIC DATA, Eurostat</sup>",
                      xaxis=dict(title="hybrid (HEV) share", tickformat=".0%"), yaxis=dict(title="BEV share", tickformat=".0%"))
    figs["clusters"] = fj(style(fig, 420))
    sd = con.execute("SELECT * FROM pub_simpson_detail ORDER BY year, mass_segment").df()
    fig = go.Figure()
    for y, col in [(2024, GREY), (2025, BLUE)]:
        g = sd[sd.year == y]
        fig.add_bar(x=g.mass_segment, y=g.avg_co2, name=f"{y} avg CO2", marker_color=col,
                    customdata=g.segment_share, hovertemplate="%{x}: %{y:.1f} g/km, %{customdata:.0%} of cars<extra></extra>")
    sim = f["simpson"]
    fig.update_layout(title=f"{sim['country']}: CO2 down in every mass segment<br><sup>yet the overall average rises: {sim['co2_2024']:.1f} -> {sim['co2_2025']:.1f} g/km</sup>", yaxis=dict(title="g/km"))
    figs["simpson"] = fj(style(fig, 380))
    al = con.execute("SELECT * FROM pub_alerts_by_month ORDER BY month").df()
    fig = go.Figure()
    fig.add_bar(x=al.month, y=al.naive_mom_alerts, name="naive alert: -25 % vs previous month", marker_color=GREY)
    fig.add_bar(x=al.month, y=al.yoy_alerts, name="alert: -25 % vs same month last year", marker_color=BLUE)
    fig.update_layout(title="Alerts by calendar month<br><sup>81 country-months each: the August dip is seasonal</sup>",
                      xaxis=dict(title="month", dtick=1))
    figs["august"] = fj(style(fig, 380))
    return figs


def lineage_svg():
    boxes = [("Sources", ["Eurostat JSON (API)", "Eurostat TSV (bulk, flags)", "Submissions CSV / Parquet", "Code lists JSON"]),
             ("Raw", ["data/raw/ (cached, fetch log)", "data/simulated/"]),
             ("Staged", ["stg_eurostat(_tsv)", "stg_eurostat_energy", "stg_submissions", "stg_vehicles", "stg_code_list"]),
             ("Model", ["validation_results", "vehicles_validated", "reconciliation", "fact_registration + 5 dims"]),
             ("Reports", ["Dashboard", "PDF report", "Power BI (TMDL)", "Decision brief"])]
    w, gap, x0 = 210, 40, 10
    parts = []
    for i, (title, items) in enumerate(boxes):
        x = x0 + i * (w + gap)
        parts.append(f'<text x="{x + w / 2}" y="20" text-anchor="middle" font-weight="700" font-size="13">{title}</text>')
        for j, it in enumerate(items):
            y = 34 + j * 44
            parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="34" rx="6" fill="#FCFCFB" stroke="#C9C7BE"/>'
                         f'<text x="{x + w / 2}" y="{y + 21}" text-anchor="middle" font-size="12">{html.escape(it)}</text>')
        if i < len(boxes) - 1:
            parts.append(f'<path d="M{x + w + 4} 120 L{x + w + gap - 6} 120" stroke="#2A78D6" stroke-width="2" marker-end="url(#a)"/>')
    return ('<svg viewBox="0 0 1250 260" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Arial">'
            '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">'
            '<path d="M0,0 L8,4 L0,8 z" fill="#2A78D6"/></marker></defs>' + "".join(parts) + "</svg>")


def tiles(items):
    return '<div class="tiles">' + "".join(f'<div class="card tile"><div class="label">{html.escape(l)}</div>'
                                           f'<div class="big">{v}</div><p>{html.escape(d)}</p></div>'
                                           for l, v, d in items) + "</div>"


def tag(kind):
    return f'<span class="tag {"pub" if kind.startswith("PUBLIC") else "sim"}">{kind}</span>'


def build():
    con = duckdb.connect(str(DB), read_only=True)
    f = collect(con)
    figs = figures(con, f)
    con.close()
    metrics = yaml.safe_load((ROOT / "catalog" / "metrics.yaml").read_text(encoding="utf-8"))
    datasets = yaml.safe_load((ROOT / "catalog" / "datasets.yaml").read_text(encoding="utf-8"))
    M = {m["id"]: m for m in metrics}

    def mdef(i):
        return f'<span class="def" title="{html.escape(M[i]["definition"])}">{html.escape(M[i]["name"])}</span>'

    esc = f["escalation"]
    big3 = "".join(f"<tr><td>{r['country']}</td><td>{r['year']}</td><td>{r['new_cars']:,.0f}</td><td>{r['bev']:,.0f}</td>"
                   f"<td>{r['bev_share']:.1%}</td><td>{r['flags'] or ''}</td></tr>" for r in f["big3"])
    tab1 = f"""{tag('PUBLIC DATA')}
<p class="lead">Figures as published by Eurostat, dataset <b>road_eqr_carpda</b> (<a href="{EUROSTAT_URL}">link</a>), extracted {f['extracted_json']}, licence CC BY 4.0.
Flags: i imputed, p provisional, e estimated, b break in series. The API (JSON) and the bulk file (TSV) were compared on {f['estat_sources']['cells']:,} cells: {f['estat_sources']['value_mismatches']} value and {f['estat_sources']['flag_mismatches']} flag mismatches.
Trends are observed, not explained.</p>
<div class="grid2"><div class="card" id="g_trend"></div><div class="card"><h3>Largest markets</h3>
<table><tr><th>Country</th><th>Year</th><th>New cars</th><th>BEV</th><th>BEV share</th><th>Flag</th></tr>{big3}</table></div></div>
<div class="card" id="g_country"></div>"""
    rules_rows = "".join(f"<tr><td>{r['rule_id']}</td><td>{html.escape(r['rule_name'])}</td><td>{r['dimension']}</td><td>{r['severity']}</td>"
                         f"<td>{int(r['rows_failed']) if r['rows_failed'] == 0 or r['rows_failed'] >= 5 else '&lt;5'}</td>"
                         f"<td>{r['fail_rate']:.3%}</td><td>{r['lots_blocked']}</td></tr>" for r in f["rules"])
    tab2 = f"""{tag('SIMULATED')}
{tiles([(M['validation_pass_rate']['name'], f"{f['pass_rate']:.1%}", f"{f['batches_passed']} of {f['batches']} batches pass every blocking rule at first submission"),
        ("Records received", f"{f['records_received'] / 1e6:.2f} M", "vehicle records in the simulated submissions (1 record = 4 registrations)"),
        ("Records validated", f"{f['records_validated'] / 1e6:.2f} M", "after removing duplicates and late batches; bad values quarantined"),
        ("Corrections logged", str(f['corrections']), "documented corrections (unit, code crosswalk, identifier case)")])}
<div class="grid2"><div class="card" id="g_rules"></div><div class="card" id="g_channels"></div></div>
<div class="grid3">
<div class="card ev"><h3>Event 1 - duplicate resubmission</h3><p>{f['e1_batch']} repeats all {f['e1_rows']:,} vehicles of {f['e1_original']}: the corrected file was appended instead of replacing the first one. Rule R03 (uniqueness) fails on 100 % of the batch; before deduplication the country-year was {f['e1_gap_naive']:+.1%} above Eurostat.</p></div>
<div class="card ev"><h3>Event 2 - unit error</h3><p>{f['e2_batch']} declares mass in tonnes ({f['e2_rows']:,} rows fail R05, 500-3,500 kg). Corrected x1000 after confirmation and logged.</p></div>
<div class="card ev"><h3>Event 7 - default values</h3><p>{f['e7_rows']:,} petrol, diesel, hybrid or LPG cars declare 0 g/km ({f['e7_rate']:.2%} of thermal rows). R08 quarantines the CO2 value but keeps the row for counts.</p></div></div>
<div class="card"><h3>Rules (one SQL query each, sql/02_validation_rules.sql)</h3><table><tr><th>Rule</th><th>Name</th><th>Dimension</th><th>Severity</th><th>Rows failed</th><th>Rate</th><th>Batches blocked</th></tr>{rules_rows}</table></div>"""
    esc_rows = "".join(f"<tr><td>{e['country']}-{e['year']}</td><td>{e['gap_pct']:+.1%}</td><td>{e['late_batches']}</td>"
                       f"<td>{e['status_after_revision'].replace('_', ' ')}</td></tr>" for e in esc)
    tab3 = f"""{tag('SIMULATED vs PUBLIC DATA')}
{tiles([(M['within_tolerance']['name'], f"{f['within_tol_validated']} / 81", "validated layer, tolerance 3 % or 200 registrations"),
        ("Naive load", f"{f['within_tol_naive']} / 81", "every on-time batch appended, unknown codes sent to OTHER"),
        ("After revision", f"{f['within_tol_revised']} / 81", "late batches loaded in the revision cycle"),
        (M['late_batches']['name'], str(f['status'].get('excluded_late', 0)), "filed after the deadline, not loaded")])}
<div class="card" id="g_recon"></div>
<div class="grid2"><div class="card" id="g_codes"></div>
<div class="card ev"><h3>Event 3 - code list change</h3><p>In {f['e3_year']} code list v2 split plug-in hybrids into PHEV-P and PHEV-D. {f['e3_country']} kept the retired code PHEV in {f['e3_batches']} batches ({f['e3_rows']:,} rows). A pipeline without lineage sends it to OTHER: the plug-in share seems to fall to {f['e3_phev_naive']:.0%}. Resolving codes against the version valid at registration (R10) and the documented crosswalk gives {f['e3_phev_valid']:.1%} ({f['e3_phev_prev']:.1%} the year before).</p>
<h3>Event 4 - escalation list (validated layer)</h3><table><tr><th>Country-year</th><th>Gap</th><th>Late batch</th><th>After revision</th></tr>{esc_rows}</table>
<p class="note">Procedure: docs/reconciliation_procedure.md. Eurostat flags are shown next to each gap: an imputed (i) or provisional (p) reference lowers confidence in the comparison, not in the submission.</p></div></div>"""
    ml = f["ml"]
    cls_rows = "".join(f"<tr><td>{c['cluster_name']}</td><td>{c['countries']}</td></tr>" for c in f["clusters"])
    tab4 = f"""{tag('SIMULATED + PUBLIC DATA')}
<div class="grid2"><div class="card" id="g_reg"></div><div class="card" id="g_clusters"></div></div>
<div class="grid2"><div class="card" id="g_simpson"></div><div class="card" id="g_august"></div></div>
<div class="grid3">
<div class="card ev"><h3>Event 6 - leakage excluded</h3><p>Classifier "will this batch fail the controls?" (logistic regression, trained on 2023-2024, tested on 2025). With <code>correction_round</code> - known only after the review - AUC is {ml['AUC with correction_round (leakage)']:.3f}: too good to be true. Without it, using intake data only: AUC {ml['AUC (test 2025)']:.2f} ({ml['AUC (test 2025, excl. code-list batches)']:.2f} without the code-list batches), recall {ml['recall at top 20 %']:.0%} when the riskiest 20 % are reviewed first (base rate {ml['base failure rate (test 2025)']:.0%}). Useful to order the review queue, not to skip controls.</p></div>
<div class="card ev"><h3>Event 5 - Simpson's paradox</h3><p>Non-plug-in cars in {f['simpson']['country']}: the average rises by {f['simpson']['overall_change']:+.1f} g/km while every mass segment falls; the mix moved to heavier cars. Report CO2 by segment (or mass-adjusted) next to the headline average.</p></div>
<div class="card ev"><h3>Event 8 - false signal, not raised</h3><p>A month-on-month rule raises {f['e8_naive']} alerts in August out of {f['e8_cm']} country-months; compared with the same month a year earlier only {f['e8_yoy']} remains. The dip is seasonal, so no Member State is queried. The real gaps (late batches) are caught by reconciliation instead.</p></div></div>
<div class="card"><h3>k-means groups (k chosen by silhouette, k = 2..5)</h3><table>{cls_rows}</table></div>"""
    mrows = "".join(f"<tr><td><b>{html.escape(m['name'])}</b><br><span class='note'>{m['data_type']}</span></td><td>{html.escape(m['definition'])}</td>"
                    f"<td><code>{html.escape(m['sql'])}</code></td><td>{html.escape(m['unit'])}</td><td>{html.escape(m['owner'])}</td></tr>" for m in metrics)
    drows = "".join(f"<tr><td><b>{html.escape(d['title'])}</b><br><span class='note'>{d['data_type']}</span></td><td>{html.escape(str(d['publisher']))}</td>"
                    f"<td>{html.escape(str(d['license']))}</td><td>{html.escape(str(d.get('accrual_periodicity', '')))}</td>"
                    f"<td>{html.escape(str(d['layer']))}</td><td>{'<br>'.join(html.escape(q) for q in d.get('known_quality', []))}</td></tr>" for d in datasets)
    tab5 = f"""{tag('CATALOGUE')}
<p class="lead">Read from <code>catalog/datasets.yaml</code> ({len(datasets)} records, fields inspired by DCAT-AP) and <code>catalog/metrics.yaml</code> ({len(metrics)} indicators). The Power BI measures are generated from the same file, so a definition changes in one place.</p>
<div class="card"><h3>Lineage: sources -> raw -> staged -> model -> reports</h3>{lineage_svg()}<p class="note">Column-level lineage for the five key indicators: docs/lineage.md. Every staged row carries source, extracted_at and load_batch_id.</p></div>
<div class="card"><h3>Indicators</h3><table><tr><th>Indicator</th><th>Definition</th><th>SQL</th><th>Unit</th><th>Owner</th></tr>{mrows}</table></div>
<div class="card"><h3>Datasets</h3><table><tr><th>Dataset</th><th>Publisher</th><th>Licence</th><th>Frequency</th><th>Layer</th><th>Known quality</th></tr>{drows}</table></div>"""

    tabs = [("EU trends", tab1), ("Validation", tab2), ("Reconciliation", tab3), ("Analysis &amp; ML", tab4), ("Catalogue &amp; lineage", tab5)]
    nav = "".join(f'<button data-t="t{i}"{" class=on" if i == 0 else ""}>{n}</button>' for i, (n, _) in enumerate(tabs))
    body = "".join(f'<section id="t{i}"{"" if i == 0 else " hidden"}>{c}</section>' for i, (_, c) in enumerate(tabs))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>EU regulatory data quality - interactive dashboard</title>
<style>
:root {{ color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; font-family:'Segoe UI', Arial, sans-serif; background:#F4F4F2; color:#0B0B0B; }}
.wrap {{ max-width:1280px; margin:0 auto; padding:20px 16px 40px; }}
h1 {{ font-size:24px; margin:0 0 4px; }} .sub {{ color:#52514E; margin:0 0 14px; font-size:14px; }}
nav {{ display:flex; gap:6px; flex-wrap:wrap; margin-bottom:12px; position:sticky; top:0; background:#F4F4F2; padding:6px 0; z-index:5; }}
nav button {{ border:1px solid #E1E0D9; background:#FCFCFB; color:#0B0B0B; padding:7px 12px; border-radius:6px; cursor:pointer; font:inherit; font-size:14px; }}
nav button.on {{ background:#2A78D6; color:#fff; border-color:#2A78D6; }}
.card {{ background:#FCFCFB; border:1px solid #E1E0D9; border-radius:8px; padding:12px 16px; margin-bottom:12px; overflow:auto; }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }} .grid3 {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:12px; }}
.tiles {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; }}
@media (max-width: 900px) {{ .grid2, .grid3, .tiles {{ grid-template-columns:1fr; }} }}
.tile .label {{ font-size:12px; font-weight:700; color:#52514E; letter-spacing:.04em; }} .tile .big {{ font-size:34px; font-weight:700; margin:2px 0; }}
.tile p {{ font-size:13px; color:#52514E; margin:0; }}
h3 {{ font-size:15px; margin:0 0 6px; }} p {{ font-size:14px; line-height:1.45; }}
.lead {{ font-size:14px; color:#2B2A27; }} .note {{ font-size:12px; color:#6B6A65; }}
.tag {{ display:inline-block; font-size:12px; font-weight:700; letter-spacing:.08em; padding:4px 9px; border-radius:4px; margin-bottom:8px; }}
.tag.pub {{ background:#E3EEFB; color:#1C5CAB; }} .tag.sim {{ background:#FBE9E0; color:#9A3B12; }}
table {{ border-collapse:collapse; width:100%; font-size:13px; }} th {{ text-align:left; color:#52514E; border-bottom:1px solid #E1E0D9; padding:4px 6px; }}
td {{ border-bottom:1px solid #EFEEE9; padding:4px 6px; vertical-align:top; }} code {{ font-size:12px; }}
.ev {{ border-left:4px solid #2A78D6; }}
footer {{ font-size:12px; color:#898781; margin-top:20px; }}
a {{ color:#1C5CAB; }}
</style></head><body><div class="wrap">
<h1>Trustworthy regulatory data: EU new-car registrations and CO2 submissions</h1>
<p class="sub">A fictional EU regulatory data unit ("the Data Unit") receives monthly vehicle-level submissions from 27 Member States, validates them, reconciles them with Eurostat and catalogues every indicator.
Labels: <span class="tag pub">PUBLIC DATA</span> as published by Eurostat · <span class="tag sim">SIMULATED</span> Member State submissions (not official data).</p>
<nav>{nav}</nav>{body}
<footer>{FOOT}. Eurostat data: CC BY 4.0. Simulated data: seed 42, scale 1 record = 4 registrations. Report (PDF): <a href="../report/eu-regulatory-data-case-study.pdf">eu-regulatory-data-case-study.pdf</a></footer>
</div>
<script>{get_plotlyjs()}</script>
<script>
const FIGS = {json.dumps(figs)};
const drawn = {{}};
function draw(sec) {{
  sec.querySelectorAll('[id^="g_"]').forEach(el => {{
    const k = el.id.slice(2);
    if (FIGS[k] && !drawn[k]) {{ Plotly.newPlot(el, FIGS[k].data, FIGS[k].layout, {{displaylogo:false, responsive:true}}); drawn[k] = 1; }}
  }});
}}
document.querySelectorAll('nav button').forEach(b => b.onclick = () => {{
  document.querySelectorAll('nav button').forEach(x => x.classList.toggle('on', x === b));
  document.querySelectorAll('section').forEach(s => s.hidden = s.id !== b.dataset.t);
  draw(document.getElementById(b.dataset.t)); window.scrollTo(0, 0);
}});
draw(document.getElementById('t0'));
</script></body></html>"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8")
    print(f"dashboard: {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    build()
