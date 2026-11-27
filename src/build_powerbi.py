"""Power BI project (PBIP: TMDL semantic model + PBIR report), generated from the DuckDB model.

    python src/build_powerbi.py

- exports the star schema and report tables to data/model/powerbi/*.csv (regenerated, not versioned)
- writes powerbi/EU_Regulatory_Data.SemanticModel (TMDL): star schema, 1-to-many relationships,
  a daily Date table marked as date table, measures generated from catalog/metrics.yaml
- writes powerbi/EU_Regulatory_Data.Report (PBIR): 4 pages (Overview, Quality, Reconciliation, Trends)
Open powerbi/EU_Regulatory_Data.pbip in Power BI Desktop and refresh. If the repository is not in
C:\\case-study-eu-regulatory, change the DataFolder parameter (Transform data > Manage parameters).
"""
import json
import shutil
import uuid

import duckdb
import yaml

from common import DB, MODEL, ROOT

NAME = "EU_Regulatory_Data"
PBI = ROOT / "powerbi"
SM = PBI / f"{NAME}.SemanticModel"
RP = PBI / f"{NAME}.Report"
CSV = MODEL / "powerbi"
DATA_FOLDER = "C:\\case-study-eu-regulatory\\data\\"  # default; change the DataFolder parameter if the repo is elsewhere
NS = uuid.UUID("6f1c2b1e-7d4a-4c1b-9a51-2f7f0e3c8a10")
FOOT = "Independent case study based on public data · fictional organisation · not affiliated with any EU institution, employer or client"


def tag(*parts):
    return str(uuid.uuid5(NS, "/".join(parts)))


# ---------------------------------------------------------------- data export
EXPORTS = {
    "dim_country": "SELECT * FROM dim_country",
    "dim_energy": "SELECT * FROM dim_energy",
    "dim_manufacturer": "SELECT * FROM dim_manufacturer",
    "dim_batch": "SELECT * FROM dim_batch",
    "fact_registration": "SELECT CAST(d.month_start AS DATE) AS month_start, f.* EXCLUDE (date_key) FROM fact_registration f JOIN dim_date d USING (date_key)",
    "validation_results": "SELECT * FROM validation_results",
    "reconciliation": "SELECT * FROM reconciliation",
    "pub_country_public": "SELECT * FROM pub_country_public",
    "pub_eu_trend": "SELECT * FROM pub_eu_trend",
}
PBI_TYPES = {"BIGINT": ("int64", "Int64.Type"), "INTEGER": ("int64", "Int64.Type"), "HUGEINT": ("int64", "Int64.Type"),
             "DOUBLE": ("double", "type number"), "DECIMAL": ("double", "type number"), "FLOAT": ("double", "type number"),
             "VARCHAR": ("string", "type text"), "DATE": ("dateTime", "type date"), "TIMESTAMP": ("dateTime", "type date"), "BOOLEAN": ("boolean", "type logical")}
FORMATS = {"gap_pct": "0.0%", "fail_rate": "0.00%", "bev_share": "0.0%", "phev_share": "0.0%"}


def export(con):
    CSV.mkdir(parents=True, exist_ok=True)
    schemas = {}
    for t, q in EXPORTS.items():
        rel = con.sql(q)
        schemas[t] = [(c, str(ty).split("(")[0]) for c, ty in zip(rel.columns, rel.types)]
        con.execute(f"COPY ({q}) TO '{(CSV / (t + '.csv')).as_posix()}' (HEADER, DELIMITER ',')")
    return schemas


# ---------------------------------------------------------------- TMDL
def table_tmdl(t, cols):
    lines = [f"table {t}", f"\tlineageTag: {tag(t)}", ""]
    for c, ty in cols:
        dt, _ = PBI_TYPES[ty]
        lines += [f"	column {c}", f"		dataType: {dt}"]
        if c.endswith("_key"):
            lines.append("		isHidden")
        if c in FORMATS:
            fmt = FORMATS[c]
        elif dt == "dateTime":
            fmt = "mmm yyyy"
        elif c in ("year", "period_month", "version", "month", "seq") or c.endswith("_key"):
            fmt = "0"
        elif dt in ("int64", "double"):
            fmt = "#,0"
        else:
            fmt = None
        if fmt:
            lines.append(f"		formatString: {fmt}")
        lines += [f"		lineageTag: {tag(t, c)}", "		summarizeBy: none", f"		sourceColumn: {c}", ""]
        if dt == "dateTime":
            lines += ["		annotation UnderlyingDateTimeDataType = Date", ""]
    out = lines
    typed = ", ".join(f'{{"{c}", {PBI_TYPES[ty][1]}}}' for c, ty in cols)
    out += [f"\tpartition {t} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
            f'\t\t\t\t\tSource = Csv.Document(File.Contents(DataFolder & "model\\powerbi\\{t}.csv"), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),',
            "\t\t\t\t\tPromoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
            f'\t\t\t\t\tTyped = Table.TransformColumnTypes(Promoted, {{{typed}}}, "en-US")',
            "\t\t\t\tin", "\t\t\t\t\tTyped", ""]
    return "\n".join(out)


DATE_TMDL = """table Date
	lineageTag: {t0}
	dataCategory: Time

	column Date
		dataType: dateTime
		isKey
		formatString: dd mmm yyyy
		lineageTag: {t1}
		summarizeBy: none
		sourceColumn: Date

		annotation UnderlyingDateTimeDataType = Date

	column Year
		dataType: int64
		formatString: 0
		lineageTag: {t2}
		summarizeBy: none
		sourceColumn: Year

	column Month
		dataType: string
		lineageTag: {t3}
		summarizeBy: none
		sourceColumn: Month
		sortByColumn: MonthNumber

	column MonthNumber
		dataType: int64
		isHidden
		lineageTag: {t4}
		summarizeBy: none
		sourceColumn: MonthNumber

	partition Date = m
		mode: import
		source =
				let
					Dates = List.Dates(#date(2023, 1, 1), Duration.Days(#date(2025, 12, 31) - #date(2023, 1, 1)) + 1, #duration(1, 0, 0, 0)),
					T = Table.FromList(Dates, Splitter.SplitByNothing(), type table [Date = date]),
					Y = Table.AddColumn(T, "Year", each Date.Year([Date]), Int64.Type),
					M = Table.AddColumn(Y, "Month", each Date.ToText([Date], "MMM", "en-US"), type text),
					N = Table.AddColumn(M, "MonthNumber", each Date.Month([Date]), Int64.Type)
				in
					N
"""

RELS = [("fact_registration", "month_start", "Date", "Date"),
        ("fact_registration", "country_key", "dim_country", "country_key"),
        ("fact_registration", "energy_key", "dim_energy", "energy_key"),
        ("fact_registration", "manufacturer_key", "dim_manufacturer", "manufacturer_key"),
        ("fact_registration", "batch_key", "dim_batch", "batch_key"),
        ("validation_results", "batch_id", "dim_batch", "batch_id"),
        ("reconciliation", "country", "dim_country", "iso2"),
        ("pub_country_public", "country", "dim_country", "iso2")]


def measures_tmdl(metrics):
    lines = ["table _Measures", f"\tlineageTag: {tag('_Measures')}", ""]
    for m in metrics:
        name = f"'{m['name']}'" if any(ch in m["name"] for ch in " %()-") else m["name"]
        desc = m["definition"].replace("\n", " ")
        lines += [f"\t/// {desc}", f"\tmeasure {name} = {m['dax']}", f"\t\tformatString: {m['format']}",
                  f"\t\tdisplayFolder: {m['data_type']}", f"\t\tlineageTag: {tag('m', m['id'])}", ""]
    lines += ["\tcolumn Value", "\t\tdataType: string", "\t\tisHidden", f"\t\tlineageTag: {tag('_Measures', 'Value')}",
              "\t\tsummarizeBy: none", "\t\tsourceColumn: Value", "",
              "\tpartition _Measures = m", "\t\tmode: import",
              '\t\tsource = #table(type table [Value = text], {})', ""]
    return "\n".join(lines)


def write_model(schemas, metrics):
    if SM.exists():
        shutil.rmtree(SM)
    d = SM / "definition"
    (d / "tables").mkdir(parents=True)
    (SM / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("sm-logical")}}, indent=2), encoding="utf-8")
    (SM / "definition.pbism").write_text(json.dumps({"version": "4.2", "settings": {}}, indent=2), encoding="utf-8")
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1606\n\n", encoding="utf-8")
    (d / "expressions.tmdl").write_text(
        f'expression DataFolder = "{DATA_FOLDER}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {tag('DataFolder')}\n\n\tannotation PBI_ResultType = Text\n\n", encoding="utf-8")
    tables = ["Date"] + list(schemas) + ["_Measures"]
    refs = "\n".join(f"ref table {t}" for t in tables)
    (d / "model.tmdl").write_text(
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n\tsourceQueryCulture: en-US\n"
        "\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
        "annotation __PBI_TimeIntelligenceEnabled = 0\n\n"
        f'annotation PBI_QueryOrder = {json.dumps(tables + ["DataFolder"])}\n\n{refs}\n', encoding="utf-8")
    (d / "relationships.tmdl").write_text("\n".join(
        f"relationship {tag('rel', a, b, c, e)}\n\tfromColumn: {a}.{b}\n\ttoColumn: {c}.{e}\n" for a, b, c, e in RELS),
        encoding="utf-8")
    (d / "tables" / "Date.tmdl").write_text(DATE_TMDL.format(**{f"t{i}": tag("Date", str(i)) for i in range(5)}),
                                            encoding="utf-8")
    for t, cols in schemas.items():
        (d / "tables" / f"{t}.tmdl").write_text(table_tmdl(t, cols), encoding="utf-8")
    (d / "tables" / "_Measures.tmdl").write_text(measures_tmdl(metrics), encoding="utf-8")


# ---------------------------------------------------------------- PBIR report (helpers adapted from an earlier case study)
VC_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.4.0/schema.json"
PAGE_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json"
PAGES_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json"
INK, INK2, MUTED, BLUE, RED = "#0B0B0B", "#52514E", "#898781", "#2A78D6", "#D03B3B"
M = "_Measures"


def raw(v):
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, (int, float)):
        s = f"{v}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"Literal": {"Value": s}}


def lit(v):
    return {"expr": raw(v)}


def color(h):
    return {"solid": {"color": lit(h)}}


def col(t, c):
    return {"Column": {"Expression": {"SourceRef": {"Entity": t}}, "Property": c}}


def meas(n):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": M}}, "Property": n}}


def qref(f):
    if "Column" in f:
        return f'{f["Column"]["Expression"]["SourceRef"]["Entity"]}.{f["Column"]["Property"]}'
    return f'{M}.{f["Measure"]["Property"]}'


def proj(f):
    return {"field": f, "queryRef": qref(f),
            "nativeQueryRef": f["Column"]["Property"] if "Column" in f else f["Measure"]["Property"]}


class Page:
    def __init__(self, pid, name):
        self.pid, self.name, self.visuals, self.n = pid, name, [], 0

    def _add(self, vid, x, y, w, h, visual, filt=None):
        self.n += 1
        v = {"$schema": VC_SCHEMA, "name": vid,
             "position": {"x": round(x), "y": round(y), "z": self.n * 1000, "height": round(h), "width": round(w),
                          "tabOrder": self.n * 1000}, "visual": visual}
        if filt:
            t, c, values = filt
            cond = {"In": {"Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": c}}],
                           "Values": [[raw(x)] for x in values]}}
            v["filterConfig"] = {"filters": [{"name": "visualFilter", "type": "Categorical", "field": col(t, c),
                                              "filter": {"Version": 2, "From": [{"Name": "t", "Entity": t, "Type": 0}],
                                                         "Where": [{"Condition": cond}]}}]}
        self.visuals.append(v)

    def chart(self, vid, vtype, x, y, w, h, roles, title, objects=None, filt=None, sort=None):
        visual = {"visualType": vtype,
                  "query": {"queryState": {r: {"projections": [proj(f) for f in fs]} for r, fs in roles.items()}},
                  "drillFilterOtherVisuals": True,
                  "visualContainerObjects": {"title": [{"properties": {"show": lit(True), "text": lit(title)}}],
                                             "subTitle": [{"properties": {"show": lit(False)}}]}}
        if sort:
            visual["query"]["sortDefinition"] = {"sort": [{"field": sort[0], "direction": sort[1]}], "isDefaultSort": False}
        if objects:
            visual["objects"] = objects
        self._add(vid, x, y, w, h, visual, filt)

    def text(self, vid, x, y, w, h, runs):
        paras = [{"textRuns": [{"value": t, "textStyle": {"fontSize": f"{s}pt", "color": c,
                                                         **({"fontWeight": "bold"} if b else {})}}]}
                 for t, s, c, b in runs]
        self._add(vid, x, y, w, h, {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paras}}]},
                                    "visualContainerObjects": {"background": [{"properties": {"show": lit(False)}}]}})

    def card(self, vid, x, y, w, h, measure, title, filt=None):
        self.chart(vid, "card", x, y, w, h, {"Values": [meas(measure)]}, title,
                   {"labels": [{"properties": {"color": color(INK), "fontSize": lit(28)}}],
                    "categoryLabels": [{"properties": {"show": lit(False)}}]}, filt)

    def slicer(self, vid, x, y, w, h, field, title):
        self.chart(vid, "slicer", x, y, w, h, {"Values": [field]}, title,
                   {"data": [{"properties": {"mode": lit("Dropdown")}}]})

    def frame(self, title, conclusion, tagtxt, source):
        self.text("title", 32, 20, 1480, 56, [(title, 22, INK, True)])
        self.text("tag", 1530, 28, 360, 40, [(tagtxt, 10, "#9A3B12" if "SIMULATED" in tagtxt else "#1C5CAB", True)])
        self.text("conclusion", 32, 76, 1856, 60, [(conclusion, 13, INK2, False)])
        self.text("footer", 32, 1036, 1856, 36, [(source + "   ·   " + FOOT, 9, MUTED, False)])

    def write(self, pages_dir):
        d = pages_dir / self.pid
        (d / "visuals").mkdir(parents=True)
        (d / "page.json").write_text(json.dumps({"$schema": PAGE_SCHEMA, "name": self.pid, "displayName": self.name,
                                                 "displayOption": "FitToPage", "height": 1080, "width": 1920},
                                                indent=2), encoding="utf-8")
        for v in self.visuals:
            (d / "visuals" / v["name"]).mkdir()
            (d / "visuals" / v["name"] / "visual.json").write_text(json.dumps(v, indent=2, ensure_ascii=False),
                                                                    encoding="utf-8")


def cols(n, x0=32, x1=1888, gap=24):
    w = (x1 - x0 - (n - 1) * gap) / n
    return [(x0 + i * (w + gap), w) for i in range(n)]


SRC_PUB = "Source: Eurostat road_eqr_carpda (CC BY 4.0)"
SRC_SIM = "SIMULATED Member State submissions (seed 42), calibrated on Eurostat volumes - not official data"


def write_report(facts):
    if RP.exists():
        shutil.rmtree(RP)
    shutil.copytree(PBI / "theme" / "StaticResources", RP / "StaticResources")  # light theme + Fluent 2 base theme
    (RP / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("rp-logical")}}, indent=2), encoding="utf-8")
    (RP / "definition.pbir").write_text(json.dumps({"version": "4.0", "datasetReference": {
        "byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2), encoding="utf-8")
    d = RP / "definition"
    pages_dir = d / "pages"
    pages_dir.mkdir(parents=True)
    (d / "version.json").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/versionMetadata/1.0.0/schema.json",
        "version": "2.0.0"}, indent=2), encoding="utf-8")
    ver = {"visual": "2.14.0", "report": "3.4.0", "page": "2.3.1"}
    report = {"$schema": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/report/3.3.0/schema.json",
              "themeCollection": {"baseTheme": {"name": "Fluent2-CY26SU10", "reportVersionAtImport": ver, "type": "SharedResources"},
                                  "customTheme": {"name": "CaseStudy_Light.json", "reportVersionAtImport": ver, "type": "RegisteredResources"}},
              "resourcePackages": [
                  {"name": "SharedResources", "type": "SharedResources",
                   "items": [{"name": "Fluent2-CY26SU10", "path": "BaseThemes/Fluent2-CY26SU10.json", "type": "BaseTheme"}]},
                  {"name": "RegisteredResources", "type": "RegisteredResources",
                   "items": [{"name": "CaseStudy_Light.json", "path": "CaseStudy_Light.json", "type": "CustomTheme"}]}],
              "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                           "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                           "useEnhancedTooltips": True, "useDefaultAggregateDisplayName": True}}
    (d / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    f = facts
    pages = []
    # 1 Overview
    p = Page("a1000000000000000001", "Overview")
    p.frame("Trustworthy regulatory data: validated, reconciled, documented",
            f"{f['pass_rate']:.1%} of batches pass every blocking rule at first submission; after validation "
            f"{f['within_tol_validated']} of 81 country-years match Eurostat within 3 %, and all 81 after the revision cycle.",
            "SIMULATED + PUBLIC DATA", SRC_SIM + " · " + SRC_PUB)
    for (x, w), (m, t) in zip(cols(6), [("Validation Pass Rate", "Batches passing all blocking rules"),
                                        ("Country-Years Within Tolerance", "Country-years within 3 % of Eurostat"),
                                        ("Late Batches", "Batches filed after the deadline"),
                                        ("Registrations", "Validated registrations (x4 scale)"),
                                        ("BEV Share", "BEV share (validated)"),
                                        ("Avg CO2 (weighted)", "Avg WLTP CO2, g/km")]):
        p.card("kpi_" + m.replace(" ", "").replace("(", "").replace(")", "").replace("%", "pct").replace("-", ""),
               x, 150, w, 130, m, t)
        p.visuals[-1]["visual"]["visualContainerObjects"]["title"][0]["properties"]["text"] = lit(t)
    (x1, w1), (x2, w2) = cols(2)
    p.chart("euTrend", "lineChart", x1, 304, w1, 700, {"Category": [col("pub_eu_trend", "year")],
                                                     "Y": [col("pub_eu_trend", "bev_share")]},
            "PUBLIC DATA - EU27 BEV share of new cars, as published by Eurostat")
    p.chart("byEnergy", "clusteredBarChart", x2, 304, w2, 700, {"Category": [col("dim_energy", "energy_label")],
                                                              "Y": [meas("Registrations")]},
            "SIMULATED - validated registrations by energy group, 2023-2025", sort=(meas("Registrations"), "Descending"))
    pages.append(p)
    # 2 Quality
    p = Page("a1000000000000000002", "Quality")
    p.frame("Twelve rules catch every planted issue before it reaches a published figure",
            "Critical rules block a batch on any failure, major rules above their threshold; warnings quarantine the value "
            "(e.g. CO2 = 0 g/km on a petrol car) but keep the row for counts.", "SIMULATED", SRC_SIM)
    p.slicer("slCountry", 32, 150, 300, 70, col("dim_batch", "country"), "Country")
    p.slicer("slYear", 356, 150, 220, 70, col("dim_batch", "year"), "Year")
    p.card("kpiPass", 600, 150, 400, 110, "Validation Pass Rate", "Validation Pass Rate")
    p.card("kpiLate", 1024, 150, 400, 110, "Late Batches", "Late Batches")
    p.chart("ruleRate", "clusteredBarChart", 32, 290, 900, 730,
            {"Category": [col("validation_results", "rule_name")], "Y": [meas("Rule Failure Rate")]},
            "Rule Failure Rate by rule (rows failed / rows checked)", sort=(meas("Rule Failure Rate"), "Descending"))
    p.chart("batchTable", "tableEx", 956, 290, 932, 730,
            {"Values": [col("validation_results", "batch_id"), col("validation_results", "rule_id"),
                        col("validation_results", "severity"), meas("Rule Failure Rate")]},
            "Blocking failures by batch and rule", filt=("validation_results", "blocks_lot", [True]),
            sort=(meas("Rule Failure Rate"), "Descending"))
    pages.append(p)
    # 3 Reconciliation
    p = Page("a1000000000000000003", "Reconciliation")
    p.frame("Two country-years stay outside tolerance after validation; both are explained by late batches",
            "Submissions (x4 scale) are compared with Eurostat by country and year, tolerance 3 % or 200 registrations. "
            "Layers: naive (as received), validated (deduplicated, crosswalk applied), revised (late batches loaded).",
            "SIMULATED vs PUBLIC DATA", SRC_SIM + " · " + SRC_PUB)
    p.slicer("slLayer", 32, 150, 300, 70, col("reconciliation", "layer"), "Layer")
    p.slicer("slYearR", 356, 150, 220, 70, col("reconciliation", "year"), "Year")
    p.card("kpiTol", 600, 150, 420, 110, "Country-Years Within Tolerance", "Country-years within tolerance (validated)")
    p.card("kpiGap", 1044, 150, 420, 110, "Reconciliation Gap %", "Reconciliation Gap % (validated)")
    p.chart("gapByCountry", "clusteredBarChart", 32, 290, 900, 730,
            {"Category": [col("reconciliation", "country")], "Y": [col("reconciliation", "gap_pct")]},
            "Gap vs Eurostat by country (selected layer and year)", sort=(col("reconciliation", "gap_pct"), "Ascending"))
    p.chart("reconTable", "tableEx", 956, 290, 932, 730,
            {"Values": [col("reconciliation", "layer"), col("reconciliation", "country"), col("reconciliation", "year"),
                        col("reconciliation", "submitted_scaled"), col("reconciliation", "eurostat_registrations"),
                        col("reconciliation", "gap_pct"), col("reconciliation", "status"), col("reconciliation", "eurostat_flags")]},
            "Outside tolerance", filt=("reconciliation", "status", ["outside_tolerance"]))
    pages.append(p)
    # 4 Trends
    p = Page("a1000000000000000004", "Trends")
    p.frame("Electrified registrations rise in both the public figures and the validated submissions",
            "Public figures are shown as published by Eurostat; simulated submissions are calibrated on them. "
            "The August dip is seasonal (same month every year), not a reporting defect.",
            "PUBLIC DATA + SIMULATED", SRC_PUB + " · " + SRC_SIM)
    p.slicer("slCountryT", 32, 150, 300, 70, col("dim_country", "country_name"), "Country")
    (x1, w1), (x2, w2) = cols(2)
    p.chart("monthly", "lineChart", x1, 240, w1, 380, {"Category": [col("Date", "Date")], "Y": [meas("Registrations")]},
            "SIMULATED - monthly validated registrations (August dip = seasonality)")
    p.chart("bevMonthly", "lineChart", x2, 240, w2, 380, {"Category": [col("Date", "Date")], "Y": [meas("BEV Share")]},
            "SIMULATED - BEV share by month")
    p.chart("pubBev", "clusteredBarChart", x1, 640, w1, 380,
            {"Category": [col("dim_country", "iso2")], "Y": [meas("Eurostat BEV Share")]},
            "PUBLIC DATA - BEV share of new cars by country, 2025, as published by Eurostat",
            filt=("pub_country_public", "year", [2025]), sort=(meas("Eurostat BEV Share"), "Descending"))
    p.chart("co2Energy", "clusteredColumnChart", x2, 640, w2, 380,
            {"Category": [col("Date", "Year")], "Y": [meas("Avg CO2 (weighted)")]},
            "SIMULATED - registration-weighted average WLTP CO2 (g/km)")
    pages.append(p)

    for pg in pages:
        pg.write(pages_dir)
    (pages_dir / "pages.json").write_text(json.dumps({"$schema": PAGES_SCHEMA, "pageOrder": [x.pid for x in pages],
                                                      "activePageName": pages[0].pid}, indent=2), encoding="utf-8")
    (PBI / f"{NAME}.pbip").write_text(json.dumps({"version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
                                                  "settings": {"enableAutoRecovery": True}}, indent=2), encoding="utf-8")


def main():
    from facts import collect
    metrics = yaml.safe_load((ROOT / "catalog" / "metrics.yaml").read_text(encoding="utf-8"))
    con = duckdb.connect(str(DB), read_only=True)
    schemas = export(con)
    facts = collect(con)
    con.close()
    PBI.mkdir(exist_ok=True)
    write_model(schemas, metrics)
    write_report(facts)
    print(f"Power BI project written: {len(schemas)} tables, {len(metrics)} measures, 4 pages")


if __name__ == "__main__":
    main()
