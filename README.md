# Trustworthy regulatory data: validating, reconciling and cataloguing EU new-car registration and CO2 submissions

**[Read the report (PDF)](https://albt-france.github.io/eu-regulatory-data-quality-case-study/report/eu-regulatory-data-case-study.pdf) · [Open the interactive dashboard](https://albt-france.github.io/eu-regulatory-data-quality-case-study/dashboard/)**

<sub>Offline copies in this repository: [`site/report/eu-regulatory-data-case-study.pdf`](site/report/eu-regulatory-data-case-study.pdf) · [`site/dashboard/index.html`](site/dashboard/index.html) (download and open in a browser)</sub>

How can an EU data unit turn heterogeneous national submissions into figures that are **correct, reconciled,
documented and traceable**, and then into clear recommendations for decision-makers?

This case study follows a **fictional EU regulatory data unit** ("the Data Unit") that receives monthly vehicle-level
submissions from the 27 Member States (2023-2025), validates them, reconciles them with Eurostat, models them for
reporting and catalogues every indicator.

- **PUBLIC DATA**: new passenger cars by type of motor energy, as published by Eurostat (`road_eqr_carpda`).
- **SIMULATED**: the Member State submissions (8.1 million vehicle records, calibrated on Eurostat, with realistic
  errors). They are never official data. Every visual carries one of the two labels.

## Key results

1. **83.7 % of batches (814 of 973) pass every blocking rule at first submission.** Twelve SQL rules catch duplicates,
   unit errors, malformed identifiers, retired codes and late filings; batches sent by CSV upload fail twice as often
   as API transfers (24 % vs 12 %).
2. **After validation, 79 of 81 country-years match Eurostat within 3 %** (78 for a naive load, 81 after the revision
   cycle). The two remaining gaps (about -8 %) are each explained by one batch filed after the deadline.
3. **Two apparent trends are artefacts, and one alert is a false signal.** A plug-in hybrid share that falls to 0 % is a
   retired code after a code list change (9.0 % once traced); a CO2 average that rises falls in every mass segment
   (Simpson's paradox); the August dip is seasonal.
4. **11 indicators are defined once** (`catalog/metrics.yaml`) and reused by SQL, the Power BI measures (generated
   from the file), the dashboard and the PDF; 10 datasets are catalogued with DCAT-AP-inspired fields and
   column-level lineage. 16 / 16 automated tests pass.

![Dashboard, EU trends tab](docs/img/dashboard.png)

## What is in the repository

| Mission of the role | Where |
|---|---|
| M1 collect, clean, integrate, validate | `src/fetch_public.py`, `sql/01_raw_to_staged.sql` (JSON-stat, TSV with flags, CSV, Parquet, JSON code lists -> staged, with lineage columns) |
| M2 analyse large datasets | `sql/06_analysis.sql`, `src/ml_basics.py` (regression, k-means, classification) |
| M3 dashboards and visuals | `powerbi/EU_Regulatory_Data.pbip` (4 pages), `site/dashboard/index.html` (5 tabs), `site/report/` |
| M4 complex, optimised SQL | `sql/` (CTEs, window functions, PIVOT/UNPIVOT), `sql/07_optimization.sql` (median of 5 runs) |
| M5 quality, validation, reconciliation | `sql/02_validation_rules.sql`, `sql/03_reconciliation.sql`, `docs/validation_rules.md`, `docs/reconciliation_procedure.md`, `docs/data_issues_log.md` |
| M6 star and snowflake models | `sql/04_star_schema.sql` (used by Power BI), `sql/05_snowflake_variant.sql` (same answer, tested) |
| M7 central catalogue of definitions | `catalog/datasets.yaml`, `catalog/metrics.yaml`, `catalog/catalog.md`, `docs/lineage.md` |
| M8 document and brief decision-makers | `docs/methodology.md`, `docs/assumptions.md`, `docs/decision_brief.md` |

One notebook walks through everything: `notebooks/eu_regulatory_data_case_study.ipynb`. Tests: `sql/99_tests.sql`
(key uniqueness, model totals = validated totals, no published count between 1 and 4, the 8 planted events found,
including the false signal not raised and the leakage column excluded).

## Methods

- **Ingestion**: official APIs only, 1 request per second, local cache, neutral User-Agent; every download is logged
  (source, URL, status, size, extraction time). The Eurostat JSON API and bulk TSV are compared cell by cell
  (6,741 cells, 0 mismatches). Eurostat flags (`i`, `p`, `e`, `b`) are split from the values and kept.
- **Validation**: 12 rules (format, range, consistency, uniqueness, completeness, domain against a versioned code
  list, timeliness), critical / major / warning severities, documented corrections, quarantine instead of guessing.
- **Reconciliation**: submissions x scale vs Eurostat by country, year and energy group; tolerance 3 % or 200
  registrations; three layers (naive, validated, revised) so each gap is traced to a pipeline step.
- **Models**: star schema (fact at batch x month x energy x manufacturer, additive CO2 sums) for Power BI; snowflake
  variant in SQL; same business question answered on both and compared.
- **Machine learning** (scikit-learn): linear regression of CO2 (R² 0.88 on a test set), k-means on the real 2025
  energy mix of the Member States (k = 4 by silhouette), logistic regression "will this batch fail?" trained on
  2023-2024 and tested on 2025 (AUC 0.61: useful to order a review queue only). A column known only after the review
  gives AUC 0.997 - leakage - and is excluded.
- **Small cells**: no published count rests on 1 to 4 vehicle records.
- **AI-assisted workflow: I used Claude, mainly to write scripts faster. I drove the project: I defined the questions, chose and validated the data sources, made the analytical decisions and checked every result.**

## How to rerun

```
pip install -r requirements.txt
python run_all.py
```

`run_all.py` downloads the public data (cached in `data/raw/`), regenerates the simulated submissions (seed 42,
about 90 MB of Parquet, not versioned), builds the DuckDB model, runs the benchmark, the models and the tests, and
rebuilds the catalogue, docs, Power BI files, dashboard, PDF and notebook. About 2 minutes on a laptop.

Then open `powerbi/EU_Regulatory_Data.pbip` in Power BI Desktop and refresh. The CSV files it reads are written to
`data/model/powerbi/` by `run_all.py`; if the repository is not in `C:\case-study-eu-regulatory`, change the
`DataFolder` parameter (Transform data > Manage parameters). The project is generated as code (TMDL model, PBIR
report); the HTML dashboard is the reference view.

## Sources and licences

| Source | Use | Licence |
|---|---|---|
| Eurostat, [New passenger cars by type of motor energy (road_eqr_carpda)](https://ec.europa.eu/eurostat/databrowser/view/road_eqr_carpda/default/table), JSON API and SDMX TSV, extracted 27 Nov 2026 | reference figures, reconciliation, clustering | CC BY 4.0 |
| Eurostat SDMX dataflow metadata for road_eqr_carpda | catalogue record (last update, observation count) | CC BY 4.0 |
| [data.europa.eu](https://data.europa.eu) search API (DCAT-AP records) | model for the catalogue fields only; no record content reused | set per record by each publisher |
| EEA, CO2 emissions from new passenger cars | planned second reconciliation source | not used: the SQL API returned HTTP 502 and the file server timed out at extraction (27 Nov 2026); no EEA figure is cited |

## Limits

- Submissions, manufacturers (`MFR01`-`MFR40`), vehicle attributes and errors are simulated; the results show the
  method, not the real data of any Member State. Assumptions: `docs/assumptions.md`.
- Scale 1:4. Very small categories (LPG/gas cars in small Member States) are noisy and suppressed below 5 records.
- Only one public reference could be used (Eurostat); the EEA vehicle-level dataset was not reachable.
- Real trends are reported as published by Eurostat, without explaining their causes. Recommendations cover data
  quality and data use only, not any EU policy.
- The batch-risk classifier is weak (AUC 0.61) by design of the simulation; it is shown with its limits.

---

Independent case study based on public data · fictional organisation · not affiliated with any EU institution, employer or client
