"""Shared constants and helpers: paths, member states, energy groups, Eurostat JSON-stat parsing."""
import datetime as dt
import gzip
import itertools
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
SIM = ROOT / "data" / "simulated"
MODEL = ROOT / "data" / "model"
DB = MODEL / "eu_regulatory.duckdb"

YEARS = [2023, 2024, 2025]
SCALE = 4  # 1 simulated vehicle record = 4 registrations (documented in docs/assumptions.md)
EU27 = ["BE", "BG", "CZ", "DK", "DE", "EE", "IE", "EL", "ES", "FR", "HR", "IT", "CY", "LV", "LT", "LU", "HU",
        "MT", "NL", "AT", "PL", "PT", "RO", "SI", "SK", "FI", "SE"]
COUNTRY_NAMES = {"BE": "Belgium", "BG": "Bulgaria", "CZ": "Czechia", "DK": "Denmark", "DE": "Germany",
                 "EE": "Estonia", "IE": "Ireland", "EL": "Greece", "ES": "Spain", "FR": "France", "HR": "Croatia",
                 "IT": "Italy", "CY": "Cyprus", "LV": "Latvia", "LT": "Lithuania", "LU": "Luxembourg",
                 "HU": "Hungary", "MT": "Malta", "NL": "Netherlands", "AT": "Austria", "PL": "Poland",
                 "PT": "Portugal", "RO": "Romania", "SI": "Slovenia", "SK": "Slovakia", "FI": "Finland",
                 "SE": "Sweden"}
# UN geoscheme sub-regions (used for the snowflake variant: country -> region)
REGION = {"BE": "Western", "DE": "Western", "FR": "Western", "LU": "Western", "NL": "Western", "AT": "Western",
          "IE": "Northern", "DK": "Northern", "EE": "Northern", "LV": "Northern", "LT": "Northern",
          "FI": "Northern", "SE": "Northern",
          "EL": "Southern", "ES": "Southern", "HR": "Southern", "IT": "Southern", "CY": "Southern",
          "MT": "Southern", "PT": "Southern", "SI": "Southern",
          "BG": "Eastern", "CZ": "Eastern", "HU": "Eastern", "PL": "Eastern", "RO": "Eastern", "SK": "Eastern"}

# Model energy groups and their Eurostat road_eqr_carpda mot_nrg components (hybrid categories overlap
# with PET/DIE in Eurostat, so only the "excluding hybrids" codes are used for petrol and diesel)
ENERGY_GROUPS = {
    "PETROL": ["PET_X_HYB"], "DIESEL": ["DIE_X_HYB"], "HEV": ["ELC_PET_HYB", "ELC_DIE_HYB"],
    "PHEV": ["ELC_PET_PI", "ELC_DIE_PI"], "BEV": ["ELC"], "OTHER": [],  # OTHER = TOTAL - the five groups
}
ENERGY_ORDER = ["PETROL", "DIESEL", "HEV", "PHEV", "BEV", "OTHER"]
THERMAL = ["PETROL", "DIESEL", "HEV", "OTHER"]

EUROSTAT_URL = "https://ec.europa.eu/eurostat/databrowser/view/road_eqr_carpda/default/table"
EUROSTAT_FLAGS = {"i": "imputed by Eurostat or other receiving agencies", "e": "estimated",
                  "b": "break in time series", "p": "provisional"}


def fetch_date(source):
    """Extraction timestamp of a source, read from the fetch log (lineage)."""
    log = pd.read_csv(RAW / "_fetch_log.csv")
    ok = log[(log.source == source) & (log.status.astype(str) == "200")]
    return ok.extracted_at.iloc[-1] if len(ok) else None


def eurostat_long():
    """Eurostat JSON-stat 2.0 -> long table (mot_nrg, geo, year, value, flag). Index = position in the
    cartesian product of the dimension categories, in the order given by `id` (freq, unit, mot_nrg, geo, time)."""
    d = json.loads((RAW / "eurostat_road_eqr_carpda.json").read_text(encoding="utf-8"))
    cats = [list(d["dimension"][k]["category"]["index"]) for k in d["id"]]
    status = d.get("status", {})
    rows = []
    for i, combo in enumerate(itertools.product(*cats)):
        v, s = d["value"].get(str(i)), status.get(str(i))
        if v is not None or s:
            r = dict(zip(d["id"], combo))
            rows.append((r["mot_nrg"], r["geo"], int(r["time"]), v, s))
    return pd.DataFrame(rows, columns=["mot_nrg", "geo", "year", "value", "flag"])


def eurostat_tsv_long():
    """Eurostat SDMX TSV (gz) -> long table; ':' = missing, flags glued to values are split into `flag`."""
    lines = gzip.open(RAW / "eurostat_road_eqr_carpda.tsv.gz", "rt", encoding="utf-8").read().splitlines()
    head = lines[0].split("\t")
    years = [h.strip() for h in head[1:]]
    rows = []
    for ln in lines[1:]:
        parts = ln.split("\t")
        freq, unit, nrg, geo = parts[0].split(",")
        for y, cell in zip(years, parts[1:]):
            cell = cell.strip()
            num, _, flag = cell.partition(" ")
            rows.append((freq, unit, nrg, geo, int(y), None if num == ":" else float(num), flag.strip() or None))
    return pd.DataFrame(rows, columns=["freq", "unit", "mot_nrg", "geo", "year", "value", "flag"])


def eurostat_energy_groups(df=None):
    """EU27 x 2023-2025 x model energy group, with the flags of the components."""
    df = eurostat_long() if df is None else df
    x = df[df.geo.isin(EU27) & df.year.isin(YEARS)]
    out = []
    for (geo, year), g in x.groupby(["geo", "year"]):
        val = dict(zip(g.mot_nrg, g.value))
        flg = dict(zip(g.mot_nrg, g.flag))
        acc = 0
        for grp in ENERGY_ORDER:
            comps = ENERGY_GROUPS[grp] or ["TOTAL"]
            if grp == "OTHER":
                v = val["TOTAL"] - acc
            else:
                v = sum(val[c] for c in comps)
                acc += v
            flags = "".join(sorted({flg[c] for c in comps if flg.get(c)}))
            out.append((geo, year, grp, v, flags or None))
    return pd.DataFrame(out, columns=["country", "year", "energy", "eurostat_registrations", "eurostat_flag"])


def today():
    return dt.date.today().isoformat()
