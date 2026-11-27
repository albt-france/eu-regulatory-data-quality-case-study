"""Fetch the public sources (Eurostat, data.europa.eu, EEA) into data/raw/ with a local cache.

Polite collection: official APIs only, at most 1 request per second, neutral User-Agent,
no retries on 403/429, no login. Every download is logged in data/raw/_fetch_log.csv
(source, url, status, bytes, extracted_at) for lineage.
"""
import csv
import datetime as dt
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
UA = "eu-data-quality-case-study/1.0"

SOURCES = {
    # name: (url, file, timeout_s)
    "eurostat_carpda_json": (
        "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/road_eqr_carpda"
        "?unit=NR&format=JSON&lang=EN&sinceTimePeriod=2013",
        "eurostat_road_eqr_carpda.json", 60),
    "eurostat_carpda_tsv": (
        "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/road_eqr_carpda/?format=TSV&compressed=true",
        "eurostat_road_eqr_carpda.tsv.gz", 60),
    "eurostat_carpda_dataflow": (
        "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/dataflow/ESTAT/road_eqr_carpda?format=JSON",
        "eurostat_road_eqr_carpda_dataflow.json", 60),
    "dataeuropa_dcat_search": (
        "https://data.europa.eu/api/hub/search/search?q=co2%20emissions%20passenger%20cars&limit=5",
        "dataeuropa_search_co2_cars.json", 60),
    "eea_co2cars_sql": (
        "https://discodata.eea.europa.eu/sql?query="
        + urllib.request.quote(
            "SELECT Year, Ms, COUNT(*) AS n, AVG([Ewltp (g/km)]) AS co2_wltp, AVG([m (kg)]) AS mass_kg "
            "FROM [CO2Emission].[latest].[co2cars] GROUP BY Year, Ms")
        + "&p=1&nrOfHits=500",
        "eea_co2cars_by_year_ms.json", 90),
    "eea_table_definition": (
        "https://sdi.eea.europa.eu/catalogue/api/records/b4044b06-2e6b-4f8e-a6e6-66e0e98bb0dd/"
        "attachments/Table-definition-cars-2025-Provisional.xlsx",
        "eea_table_definition_cars.xlsx", 45),
}

_last = [0.0]


def recently_failed(name, rows, days=7):
    """A source that failed in the last `days` days is not requested again (no retry loop on a failing server)."""
    now = dt.datetime.now(dt.timezone.utc)
    for r in rows:
        if r["source"] == name and str(r["status"]) != "200":
            t = dt.datetime.strptime(r["extracted_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            if (now - t).days < days:
                return r["status"]
    return None


def fetch(name, force=False):
    url, fname, timeout = SOURCES[name]
    out = RAW / fname
    if out.exists() and out.stat().st_size > 0 and not force:
        return "cached", out.stat().st_size
    wait = 1.0 - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        return f"http {e.code}", 0
    except Exception as e:  # timeout, DNS, connection reset
        return f"error {type(e).__name__}", 0
    out.write_bytes(body)
    return status, len(body)


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    log = RAW / "_fetch_log.csv"
    rows = list(csv.DictReader(log.open(encoding="utf-8"))) if log.exists() else []
    for name in SOURCES:
        failed = recently_failed(name, rows) if "--retry" not in sys.argv else None
        if failed and not (RAW / SOURCES[name][1]).exists():
            print(f"{name:28s} skipped (failed recently: {failed}; use --retry)")
            continue
        status, size = fetch(name)
        if status != "cached":
            rows.append({"source": name, "url": SOURCES[name][0], "status": status, "bytes": size,
                         "extracted_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        print(f"{name:28s} {status} {size}")
    with log.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["source", "url", "status", "bytes", "extracted_at"])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    sys.exit(main())
