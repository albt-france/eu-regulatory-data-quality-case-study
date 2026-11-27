"""Simulate the annual vehicle-level submissions of the 27 Member States to "the Data Unit" (fictional).

SIMULATED DATA - not official data. Volumes per country, year and energy group are calibrated on the
public Eurostat table road_eqr_carpda (scale 1:4, see docs/assumptions.md); mass, power and CO2 follow
plausible, documented assumptions. Manufacturers are fictional (MFR01-MFR40), vehicles are identifiers only
(V00000001...), never VIN-like numbers. Seed 42.

Outputs (data/simulated/):
  vehicles/            Parquet, hive-partitioned by year and country (~8 million rows)
  submissions.csv      one row per submitted batch (CSV, like a portal export)
  code_lists.json      energy code lists with validity dates (v1 2023-2024, v2 from 2025)
  validation_rules.csv rules, severities and lot thresholds
  review_log.csv       corrections recorded after past reviews (contains correction_round)
  data/_hidden_truth.csv  the 8 planted events (removed before publishing)
"""
import datetime as dt
import json
import shutil

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.dataset as ds

from common import EU27, ROOT, SCALE, SIM, YEARS, eurostat_energy_groups, eurostat_long

SEED = 42
rng = np.random.default_rng(SEED)

N_MFR = 40
MFR = [f"MFR{i:02d}" for i in range(1, N_MFR + 1)]
GROUP_OF = {m: f"GRP{(i * 7) % 8 + 1:02d}" for i, m in enumerate(MFR)}  # fictional groups for the snowflake
SEASON = np.array([0.085, 0.084, 0.098, 0.086, 0.090, 0.091, 0.087, 0.055, 0.086, 0.084, 0.082, 0.092])
SEASON = SEASON / SEASON.sum()  # August dip = normal seasonality (event 8, a false signal)

# energy -> (mass mean, mass sd, kW per kg)
MASS = {"PETROL": (1300, 180, 0.070), "DIESEL": (1600, 220, 0.068), "HEV": (1500, 180, 0.070),
        "PHEV": (1950, 220, 0.090), "BEV": (1900, 260, 0.085), "OTHER": (1350, 180, 0.060)}
# energy -> (intercept, g/km per kg, g/km per kW, noise sd)
CO2 = {"PETROL": (35, 0.065, 0.25, 8), "DIESEL": (25, 0.060, 0.20, 8), "HEV": (15, 0.052, 0.15, 7),
       "OTHER": (30, 0.058, 0.22, 8), "PHEV": (5, 0.012, 0.03, 4), "BEV": (0, 0, 0, 0)}

E1 = ("PL", 2024, 6)       # batch appended again as SUB-PL-2024-13 (duplicate)
E2 = ("CZ", 2023, 5)       # mass declared in tonnes
E3 = ("BE", 2025)          # retired code PHEV still used under code list v2
E4 = [("AT", 2024, 12, "2025-04-10"), ("SE", 2025, 11, "2026-04-02")]  # filed after the deadline
E5 = ("HU", 2025)          # Simpson: heavier mix, lower CO2 in every mass segment
E7_RATE = 0.003            # thermal vehicles with CO2 = 0 g/km (default value entered)


def mfr_weights():
    base = 1 / np.arange(1, N_MFR + 1) ** 0.9
    bev_tilt = np.ones(N_MFR)
    bev_tilt[[2, 6, 11, 17, 23]] = 6.0       # a few BEV-focused fictional manufacturers
    country = {c: base * rng.lognormal(0, 0.5, N_MFR) for c in EU27}
    return country, bev_tilt


def simulate_block(country, year, energy, n, w, phev_diesel_share):
    m_mu, m_sd, kw = MASS[energy]
    mfr_idx = rng.choice(N_MFR, size=n, p=w / w.sum())
    mfr_off = MFR_OFFSET[mfr_idx]
    mass = rng.normal(m_mu, m_sd, n) + mfr_off
    if (country, year) == E5 and energy in ("PETROL", "DIESEL", "HEV", "OTHER"):
        mass += 220
    mass = np.clip(mass, 750, 3200)
    power = np.clip(kw * mass + rng.normal(0, 15, n), 40, 600)
    a, b, c, sd = CO2[energy]
    yf = 1 - 0.02 * (year - 2023)
    if energy == "BEV":
        co2 = np.zeros(n)
    else:
        co2 = (a + b * mass + c * power) * yf + rng.normal(0, sd, n)
        if (country, year) == E5 and energy != "PHEV":
            co2 *= 0.93
        co2 = np.clip(np.round(co2), 1, None)
    erange = np.full(n, np.nan)
    if energy == "BEV":
        erange = np.clip(rng.normal(420, 80, n), 150, 750).round()
    elif energy == "PHEV":
        erange = np.clip(rng.normal(70, 15, n), 25, 140).round()
    # energy code as submitted
    if energy == "PHEV":
        if year <= 2024 or (country, year) == E3:
            code = np.full(n, "PHEV", dtype=object)
        else:
            code = np.where(rng.random(n) < phev_diesel_share, "PHEV-D", "PHEV-P").astype(object)
    else:
        code = np.full(n, {"PETROL": "PET", "DIESEL": "DIE", "HEV": "HEV", "BEV": "BEV", "OTHER": "OTH"}[energy],
                       dtype=object)
    month = rng.choice(12, size=n, p=SEASON_C[country]) + 1
    return pd.DataFrame({"country": country, "year": year, "reg_month": month.astype("int8"),
                         "manufacturer_id": np.array(MFR, dtype=object)[mfr_idx], "energy_code": code,
                         "energy_true": energy, "mass_kg": mass.round(), "power_kw": power.round(),
                         "co2_wltp_gkm": co2, "electric_range_km": erange})


def main():
    global MFR_OFFSET, SEASON_C
    SIM.mkdir(parents=True, exist_ok=True)
    est = eurostat_energy_groups()
    raw = eurostat_long()
    MFR_OFFSET = rng.normal(0, 80, N_MFR)
    SEASON_C = {c: rng.dirichlet(SEASON * 3000) for c in EU27}
    cw, bev_tilt = mfr_weights()

    frames = []
    for (country, year), g in est.groupby(["country", "year"], sort=True):
        r = raw[(raw.geo == country) & (raw.year == year)].set_index("mot_nrg").value
        phev_d = r["ELC_DIE_PI"] / max(r["ELC_PET_PI"] + r["ELC_DIE_PI"], 1)
        for e in g.itertuples():
            n = int(round(e.eurostat_registrations / SCALE * (1 + rng.normal(0, 0.004))))
            if n <= 0:
                continue
            w = cw[country] * (bev_tilt if e.energy in ("BEV", "PHEV") else 1)
            frames.append(simulate_block(country, year, e.energy, n, w, phev_d))
    v = pd.concat(frames, ignore_index=True)
    v = v.sort_values(["year", "country", "reg_month"], kind="stable").reset_index(drop=True)
    v["vehicle_id"] = [f"V{i:08d}" for i in range(1, len(v) + 1)]
    v["batch_id"] = "SUB-" + v.country + "-" + v.year.astype(str) + "-" + v.reg_month.map("{:02d}".format)

    # ---- submissions (one batch per country x year x month) ----
    sub = v.groupby(["batch_id", "country", "year", "reg_month"], as_index=False).size().rename(
        columns={"size": "rows", "reg_month": "period_month"})
    chan_pref = {c: rng.choice(["PORTAL_XML", "CSV_UPLOAD", "API"], p=[0.45, 0.30, 0.25]) for c in EU27}
    sub["channel"] = [chan_pref[c] if rng.random() < 0.85 else rng.choice(["PORTAL_XML", "CSV_UPLOAD", "API"])
                      for c in sub.country]
    month_end = pd.to_datetime(dict(year=sub.year, month=sub.period_month, day=1)) + pd.offsets.MonthEnd(0)
    sub["lag_days"] = rng.integers(5, 46, len(sub))
    sub["filed_at"] = (month_end + pd.to_timedelta(sub.lag_days, unit="D")).dt.date
    sub["deadline"] = [dt.date(y + 1, 2, 28) for y in sub.year]
    sub["version"] = 1
    sub["replaces_batch"] = None
    sub["seq"] = sub.period_month
    for c, y, m, d in E4:
        i = sub.batch_id == f"SUB-{c}-{y}-{m:02d}"
        sub.loc[i, "filed_at"] = dt.date.fromisoformat(d)
        sub.loc[i, "lag_days"] = (pd.Timestamp(d) - month_end[i]).dt.days

    # ---- lot-level risk -> random quality issues (drives the "lot at risk" classifier) ----
    cq = {c: rng.normal(0, 0.9) for c in EU27}
    small = sub.rows < 2000
    logit = (-3.4 + 2.2 * (sub.channel == "CSV_UPLOAD") + 0.9 * (sub.channel == "PORTAL_XML")
             + 0.06 * (sub.lag_days - 25) + 1.0 * small + sub.country.map(cq))
    risky = rng.random(len(sub)) < 1 / (1 + np.exp(-logit))
    sub["risky"] = risky
    issues = {}
    for b in sub.batch_id[risky]:
        issues[b] = list(rng.choice(["missing_mass", "power_in_w", "bad_id", "co2_typo", "row_count"],
                                    size=rng.integers(1, 3), replace=False))
    v = v.set_index("batch_id", drop=False)
    v["mass_kg"] = v.mass_kg.astype("float64")
    bidx = {b: np.flatnonzero(v.batch_id.values == b) for b in issues}
    for b, kinds in issues.items():
        idx = bidx[b]
        for k in kinds:
            sel = idx[rng.random(len(idx)) < rng.uniform(0.02, 0.06)]
            if k == "missing_mass":
                v.iloc[sel, v.columns.get_loc("mass_kg")] = np.nan
            elif k == "power_in_w":
                v.iloc[sel, v.columns.get_loc("power_kw")] = v.power_kw.values[sel] * 1000
            elif k == "bad_id":
                sel = sel[: max(1, len(sel) // 3)]
                v.iloc[sel, v.columns.get_loc("vehicle_id")] = [s.replace("V", "v", 1) for s in v.vehicle_id.values[sel]]
            elif k == "co2_typo":
                th = sel[np.isin(v.energy_true.values[sel], ["PETROL", "DIESEL"])]
                v.iloc[th, v.columns.get_loc("co2_wltp_gkm")] = v.co2_wltp_gkm.values[th] * 10
            elif k == "row_count":
                sub.loc[sub.batch_id == b, "declared_rows_delta"] = int(rng.integers(5, 60))
    v = v.reset_index(drop=True)
    # background noise below every lot threshold
    noise = rng.random(len(v)) < 0.0001
    v.loc[noise, "mass_kg"] = np.nan

    # E2: mass in tonnes
    b2 = f"SUB-{E2[0]}-{E2[1]}-{E2[2]:02d}"
    v.loc[v.batch_id == b2, "mass_kg"] = (v.loc[v.batch_id == b2, "mass_kg"] / 1000).round(3)
    # E7: CO2 = 0 on 0.3 % of thermal vehicles
    th = v.energy_true.isin(["PETROL", "DIESEL", "HEV", "OTHER"]).values
    e7 = th & (rng.random(len(v)) < E7_RATE)
    v.loc[e7, "co2_wltp_gkm"] = 0.0
    # E1: lot 06 sent again and appended as lot 13
    b1 = f"SUB-{E1[0]}-{E1[1]}-{E1[2]:02d}"
    dup = v[v.batch_id == b1].copy()
    dup["batch_id"] = f"SUB-{E1[0]}-{E1[1]}-13"
    v = pd.concat([v, dup], ignore_index=True)
    s1 = sub[sub.batch_id == b1].iloc[0].copy()
    s1["batch_id"], s1["seq"], s1["version"], s1["replaces_batch"] = dup.batch_id.iloc[0], 13, 2, b1
    s1["filed_at"] = dt.date(2024, 9, 20)
    s1["lag_days"] = (pd.Timestamp("2024-09-20") - pd.Timestamp("2024-06-30")).days
    s1["risky"] = False
    sub = pd.concat([sub, s1.to_frame().T], ignore_index=True)

    sub["declared_rows"] = sub.rows + sub.get("declared_rows_delta", 0).fillna(0).astype(int)
    sub = sub.drop(columns=["declared_rows_delta"], errors="ignore")

    # ---- truth of lot failure (as the Data Unit's past review recorded it) -> review_log ----
    fail = set(issues) | {b2, dup.batch_id.iloc[0]} | {f"SUB-{c}-{y}-{m:02d}" for c, y, m, _ in E4}
    fail |= set(sub.batch_id[(sub.country == E3[0]) & (sub.year == E3[1])])
    rl = []
    for b in sorted(fail):
        rounds = 1 + int(rng.random() < 0.35)
        reason = ("; ".join(issues[b]) if b in issues else
                  "duplicate resubmission" if b == dup.batch_id.iloc[0] else
                  "mass unit" if b == b2 else "late filing" if b.endswith(("AT-2024-12", "SE-2025-11"))
                  else "retired energy code")
        fd = sub.loc[sub.batch_id == b, "filed_at"].iloc[0]
        rl.append((b, fd + dt.timedelta(days=int(rng.integers(10, 40))), rounds, reason))
    review = pd.DataFrame(rl, columns=["batch_id", "review_date", "correction_round", "issue_summary"])

    # ---- write ----
    out_v = SIM / "vehicles"
    if out_v.exists():
        shutil.rmtree(out_v)
    cols = ["vehicle_id", "batch_id", "reg_month", "manufacturer_id", "energy_code", "mass_kg", "power_kw",
            "co2_wltp_gkm", "electric_range_km", "year", "country"]
    t = pa.Table.from_pandas(v[cols], preserve_index=False)
    ds.write_dataset(t, out_v, format="parquet", partitioning=["year", "country"], partitioning_flavor="hive",
                     existing_data_behavior="overwrite_or_ignore", max_rows_per_group=500_000)
    sub = sub.sort_values(["country", "year", "seq"])
    sub[["batch_id", "country", "year", "period_month", "seq", "version", "replaces_batch", "channel",
         "filed_at", "deadline", "declared_rows"]].to_csv(SIM / "submissions.csv", index=False)
    review.to_csv(SIM / "review_log.csv", index=False)
    pd.DataFrame({"manufacturer_id": MFR, "group_id": [GROUP_OF[m] for m in MFR]}).to_csv(
        SIM / "manufacturers.csv", index=False)

    code_lists = {"code_list": "ENERGY_TYPE", "versions": [
        {"version": "v1", "valid_from": "2023-01-01", "valid_to": "2024-12-31", "codes": [
            {"code": "PET", "label": "Petrol (excluding hybrids)", "group": "PETROL"},
            {"code": "DIE", "label": "Diesel (excluding hybrids)", "group": "DIESEL"},
            {"code": "HEV", "label": "Hybrid electric (not chargeable)", "group": "HEV"},
            {"code": "PHEV", "label": "Plug-in hybrid (any fuel)", "group": "PHEV"},
            {"code": "BEV", "label": "Battery electric", "group": "BEV"},
            {"code": "OTH", "label": "Other (LPG, natural gas, hydrogen, other)", "group": "OTHER"}]},
        {"version": "v2", "valid_from": "2025-01-01", "valid_to": None, "codes": [
            {"code": "PET", "label": "Petrol (excluding hybrids)", "group": "PETROL"},
            {"code": "DIE", "label": "Diesel (excluding hybrids)", "group": "DIESEL"},
            {"code": "HEV", "label": "Hybrid electric (not chargeable)", "group": "HEV"},
            {"code": "PHEV-P", "label": "Plug-in hybrid petrol-electric", "group": "PHEV"},
            {"code": "PHEV-D", "label": "Plug-in hybrid diesel-electric", "group": "PHEV"},
            {"code": "BEV", "label": "Battery electric", "group": "BEV"},
            {"code": "OTH", "label": "Other (LPG, natural gas, hydrogen, other)", "group": "OTHER"}]}],
        "crosswalk": [{"from_version": "v1", "from_code": "PHEV", "to_version": "v2", "to_group": "PHEV",
                       "note": "retired 2025-01-01; split into PHEV-P and PHEV-D"}]}
    (SIM / "code_lists.json").write_text(json.dumps(code_lists, indent=2), encoding="utf-8")

    rules = pd.DataFrame([
        ("R01", "vehicle_id format", "format", "vehicle_id", "matches ^V[0-9]{8}$", "critical", 0.0, "reject lot, ask resubmission"),
        ("R02", "country matches batch", "consistency", "country", "row country = batch country", "critical", 0.0, "reject lot"),
        ("R03", "vehicle_id unique", "uniqueness", "vehicle_id", "no duplicate across loaded batches", "critical", 0.0, "drop duplicate batch, keep first"),
        ("R04", "mass present", "completeness", "mass_kg", "not null", "major", 0.01, "query Member State"),
        ("R05", "mass in range", "range", "mass_kg", "500 <= mass_kg <= 3500", "major", 0.01, "check unit, correct after confirmation"),
        ("R06", "power in range", "range", "power_kw", "20 <= power_kw <= 800", "major", 0.01, "check unit (W vs kW)"),
        ("R07", "CO2 in range", "range", "co2_wltp_gkm", "0 <= co2 <= 500", "major", 0.01, "query Member State"),
        ("R08", "CO2 consistent with energy", "consistency", "co2_wltp_gkm", "thermal or hybrid => co2 > 0", "warning", None, "quarantine CO2 value (row kept for counts)"),
        ("R09", "BEV has zero CO2 and a range", "consistency", "co2_wltp_gkm, electric_range_km", "BEV => co2 = 0 and range not null", "major", 0.01, "query Member State"),
        ("R10", "energy code valid for code list version", "domain", "energy_code", "code in code list valid at registration year", "major", 0.01, "apply crosswalk after confirmation"),
        ("R11", "filed before deadline", "timeliness", "filed_at", "filed_at <= deadline", "critical", 0.0, "not loaded; queue for revision cycle"),
        ("R12", "declared rows = received rows", "completeness", "declared_rows", "declared_rows = count(*)", "major", 0.0, "query Member State"),
    ], columns=["rule_id", "rule_name", "dimension", "column_checked", "check_logic", "severity",
                "lot_fail_threshold", "action"])
    rules.to_csv(SIM / "validation_rules.csv", index=False)

    truth = pd.DataFrame([
        (1, "duplicate resubmission", f"{dup.batch_id.iloc[0]} repeats every vehicle of {b1}", "R03 uniqueness; PL 2024 above Eurostat before dedup"),
        (2, "unit error", f"{b2} declares mass in tonnes", "R05 range fails on 100% of rows"),
        (3, "code list change", "BE 2025 still uses retired code PHEV", "R10 domain; PHEV share seems to drop; lineage + crosswalk"),
        (4, "late batches", "AT-2024-12 and SE-2025-11 filed after deadline, not loaded", "R11; reconciliation gap > 3%"),
        (5, "Simpson's paradox", "HU 2024->2025 non-plug-in CO2 up overall, down in each mass segment", "segment analysis"),
        (6, "leakage", "correction_round known only after review", "classifier AUC ~1 with it; excluded"),
        (7, "default values", f"{int(e7.sum())} thermal vehicles with CO2 = 0 ({E7_RATE:.1%})", "R08 consistency"),
        (8, "false signal", "August dip in every country is seasonal", "year-on-year check; not raised"),
    ], columns=["event", "type", "where", "expected_detection"])
    truth.to_csv(ROOT / "data" / "_hidden_truth.csv", index=False)
    print(f"vehicles={len(v):,} batches={len(sub)} risky={int(sub.risky.sum())} failing={len(fail)} e7={int(e7.sum())}")


if __name__ == "__main__":
    main()
