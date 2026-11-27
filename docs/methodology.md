# Methodology

## Pipeline
`python run_all.py`: fetch public sources (cached, 1 request per second) -> simulate submissions -> SQL 01-06 in
DuckDB (staging, validation, reconciliation, star and snowflake models, analysis) -> SQL 07 benchmark -> machine
learning -> SQL 99 tests -> catalogue, docs, Power BI project, dashboard, PDF, notebook.

## Statistics
- **Registration-weighted average CO2**: sum of valid CO2 values / number of valid values; additive columns
  (`co2_sum`, `co2_n`) in the fact table so any slice re-weights correctly. Never an average of averages.
- **Shares** are ratios of sums at the requested level.
- **Segment analysis** (Simpson's paradox): non-plug-in cars in four mass segments (<1,200; 1,200-1,499;
  1,500-1,799; 1,800+ kg). A country is flagged when its overall average rises while every segment falls.
- **Seasonality**: an alert compares a month with the same month a year earlier (year-on-year), not with the previous
  month. Month-on-month alerts are kept only to show the false signal.

## Machine learning (scikit-learn, `src/ml_basics.py`)
| Task | Data | Model | Validation | Result | Limit |
|---|---|---|---|---|---|
| Regression: CO2 ~ mass + power + energy | 200,000 simulated non-plug-in cars, 2025 | linear regression | 80/20 split | R² 0.88, MAE 6.3 g/km | the simulated relation is linear by construction; on real data, expect lower fit and non-linear terms |
| Clustering: Member States by energy mix | real Eurostat 2025 shares (6 groups), standardised | k-means, k by silhouette (2-5) | silhouette | k = 4 | 27 points, silhouette about 0.3: groups are descriptive, not stable types |
| Classification: will a batch fail the controls? | 973 simulated batches, intake data only | logistic regression, balanced classes | train 2023-2024, test 2025 | AUC 0.61 (0.70 without the code-list batches) | weak signal; useful to order a review queue, never to skip a control |

**Leakage check.** `correction_round` (number of review rounds) exists only after the review. With it, AUC = 0.997;
the column is excluded. Rule: a feature is allowed only if it is known at the moment the prediction is used.

## Data models
- **Star** (`sql/04`, Power BI): `fact_registration` (batch x month x energy x manufacturer, additive measures) and
  five dimensions (date, country, energy, manufacturer, batch). Fewer joins, simple DAX, what Power BI expects.
- **Snowflake** (`sql/05`): manufacturer -> group, country -> region, energy -> family normalised into separate tables.
  Same answer (tested), 8 dimension tables and 7 joins instead of 5 and 4. Choose it when the hierarchies are
  maintained by other teams or reused by several facts; keep the star for reporting.

## SQL optimisation (`sql/07`)
Same result, median of 5 runs: the slow query reads every column (`SELECT *`), filters on a cast of the partition
key and recomputes the BEV count with a correlated subquery; the optimised query filters on the partition key
(pruning), reads two columns and uses one conditional aggregation (`COUNT(*) FILTER (WHERE ...)`). DuckDB already
decorrelates part of the slow query, so the gain (about 3x) is smaller than on a classic row-store database.

## Small cells
No published count rests on 1 to 4 vehicle records: such counts are shown as `<5` or suppressed, both sides of a
comparison together (`pub_*` tables, tested in `sql/99_tests.sql`). The Power BI CSV extracts are regenerated
locally and not versioned.
