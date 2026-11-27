"""Basic machine learning (M2): regression, clustering, classification. Results -> DuckDB tables ml_*.

1. Regression (SIMULATED): WLTP CO2 ~ mass + power + energy group, non-plug-in cars, 2025, 200k-row sample,
   80/20 split. Shows how much of CO2 the declared attributes explain, and which records do not fit.
2. Clustering (PUBLIC DATA): k-means on the 2025 energy mix of the 27 Member States as published by Eurostat;
   k chosen by silhouette (k = 2..5, so that each group keeps several countries) on standardised shares.
3. Classification (SIMULATED): "will this batch fail the controls?", using only what is known at intake.
   Trained on 2023-2024, tested on 2025. The column correction_round is known only after the review:
   with it the model looks perfect (leakage), so it is excluded.
"""
import duckdb
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (average_precision_score, mean_absolute_error, r2_score, recall_score,
                             precision_score, roc_auc_score, silhouette_score)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from common import DB

SEED = 42


def regression(con):
    df = con.execute("""
        SELECT co2_wltp_gkm AS co2, mass_kg, power_kw, energy_group
        FROM (SELECT * FROM vehicles_validated
        WHERE year = 2025 AND energy_group IN ('PETROL','DIESEL','HEV','OTHER')
          AND co2_wltp_gkm IS NOT NULL AND mass_kg IS NOT NULL AND power_kw IS NOT NULL
        ) USING SAMPLE reservoir(200000 ROWS) REPEATABLE (42)""").df()
    X, y = df[["mass_kg", "power_kw", "energy_group"]], df.co2
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=SEED)
    pre = ColumnTransformer([("num", "passthrough", ["mass_kg", "power_kw"]),
                             ("cat", OneHotEncoder(drop=["PETROL"]), ["energy_group"])])
    m = make_pipeline(pre, LinearRegression()).fit(Xtr, ytr)
    p = m.predict(Xte)
    names = [n.split("__")[1].replace("energy_group_", "energy=") for n in m[0].get_feature_names_out()]
    coefs = pd.DataFrame({"term": ["intercept"] + names, "coefficient": [m[-1].intercept_, *m[-1].coef_]})
    metrics = pd.DataFrame([{"model": "regression", "metric": "R2 (test)", "value": r2_score(yte, p)},
                            {"model": "regression", "metric": "MAE g/km (test)", "value": mean_absolute_error(yte, p)},
                            {"model": "regression", "metric": "rows (train+test)", "value": len(df)}])
    resid = pd.DataFrame({"actual": yte.values, "predicted": p})
    resid = resid.sample(3000, random_state=SEED)
    return coefs, metrics, resid


def clustering(con):
    mix = con.execute("SELECT * FROM an_country_mix_2025 ORDER BY country").df().set_index("country")
    cols = ["PETROL", "DIESEL", "HEV", "PHEV", "BEV", "OTHER"]
    Z = StandardScaler().fit_transform(mix[cols])
    scores = {k: silhouette_score(Z, KMeans(k, n_init=20, random_state=SEED).fit_predict(Z)) for k in range(2, 6)}
    k = max(scores, key=scores.get)
    lab = KMeans(k, n_init=20, random_state=SEED).fit_predict(Z)
    out = mix.reset_index()
    out["cluster"] = lab
    # name clusters by their dominant feature, ordered by BEV share
    prof = out.groupby("cluster")[cols].mean()
    order = prof.BEV.sort_values(ascending=False).index
    # name each group by the energy type most above the EU average (z-scored centroid)
    zc = pd.DataFrame(Z, columns=cols).groupby(lab).mean()
    label = {"PETROL": "petrol", "DIESEL": "diesel", "HEV": "hybrid", "PHEV": "plug-in hybrid", "BEV": "BEV",
             "OTHER": "LPG/gas & other"}
    names = {c: f"C{i + 1}: high {label[zc.loc[c].idxmax()]}" for i, c in enumerate(order)}
    out["cluster_name"] = out.cluster.map(names)
    sil = pd.DataFrame([{"model": "clustering", "metric": f"silhouette k={kk}", "value": v} for kk, v in scores.items()]
                       + [{"model": "clustering", "metric": "chosen k", "value": k}])
    return out, sil


def classification(con):
    df = con.execute("SELECT * FROM an_lot_features").df()
    feats = ["channel", "log_declared_rows", "lag_days", "prior_year_fail_rate", "version", "period_month"]
    tr, te = df[df.year < 2025], df[df.year == 2025]

    def fit(cols):
        num = [c for c in cols if c != "channel"]
        pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), ["channel"]),
                                 ("num", StandardScaler(), num)])
        m = make_pipeline(pre, LogisticRegression(max_iter=1000, class_weight="balanced")).fit(tr[cols], tr.failed)
        p = m.predict_proba(te[cols])[:, 1]
        return m, p

    rows = []
    _, p_leak = fit(feats + ["correction_round"])
    rows.append({"model": "classification", "metric": "AUC with correction_round (leakage)", "value": roc_auc_score(te.failed, p_leak)})
    m, p = fit(feats)
    rows += [{"model": "classification", "metric": "AUC (test 2025)", "value": roc_auc_score(te.failed, p)},
             {"model": "classification", "metric": "average precision (test 2025)", "value": average_precision_score(te.failed, p)},
             {"model": "classification", "metric": "base failure rate (test 2025)", "value": te.failed.mean()}]
    # review capacity: check the 20 % riskiest batches first
    cut = np.quantile(p, 0.8)
    flag = (p >= cut).astype(int)
    rows += [{"model": "classification", "metric": "recall at top 20 %", "value": recall_score(te.failed, flag)},
             {"model": "classification", "metric": "precision at top 20 %", "value": precision_score(te.failed, flag)},
             {"model": "classification", "metric": "batches train / test", "value": len(tr)},
             {"model": "classification", "metric": "batches test", "value": len(te)}]
    # without the 12 BE 2025 batches (failed because of the code list change, not predictable from intake data)
    keep = ~((te.country == "BE") & (te.year == 2025))
    rows.append({"model": "classification", "metric": "AUC (test 2025, excl. code-list batches)",
                 "value": roc_auc_score(te.failed[keep], p[keep.values])})
    names = list(m[0].get_feature_names_out())
    coef = pd.DataFrame({"feature": [n.split("__")[1] for n in names], "coefficient": m[-1].coef_[0]})
    return pd.DataFrame(rows), coef


def main():
    con = duckdb.connect(str(DB))
    coefs, reg_m, resid = regression(con)
    clusters, sil = clustering(con)
    cls_m, cls_coef = classification(con)
    metrics = pd.concat([reg_m, sil, cls_m], ignore_index=True)
    for name, df in {"ml_metrics": metrics, "ml_regression_coefs": coefs, "ml_regression_sample": resid,
                     "pub_clusters": clusters, "ml_classifier_coefs": cls_coef}.items():
        con.register("t", df)
        con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM t")
        con.unregister("t")
    con.close()
    print(metrics.assign(value=metrics.value.round(3)).to_string(index=False))


if __name__ == "__main__":
    main()
