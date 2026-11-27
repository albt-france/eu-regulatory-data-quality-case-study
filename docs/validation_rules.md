# Validation rules

Twelve rules, one SQL query each (`sql/02_validation_rules.sql`), run on every batch at load. Output: table
`validation_results` (rule, batch, rows checked, rows failed, failure rate, blocks the batch or not).
Rules, severities and thresholds are data (`data/simulated/validation_rules.csv`), not code.

## Severity and batch status

| Severity | Batch fails when | Effect on the rows |
|---|---|---|
| critical | at least one row fails | batch rejected or corrected before use |
| major | failure rate above the rule threshold (1 %, or 0 for row counts) | batch flagged; values corrected after confirmation or quarantined |
| warning | never | value quarantined (set to NULL in `vehicles_validated`), row kept for counts |

Batch status in `batch_status`: `passed`, `failed_corrected`, `rejected_duplicate`, `excluded_late`.

## Rules

| Rule | Dimension | Check | Severity | Threshold | Action |
|---|---|---|---|---|---|
| R01 | format | `vehicle_id` matches `^V[0-9]{8}$` | critical | 0 | normalise case at staging, ask for a fix at source |
| R02 | consistency | row country = batch country | critical | 0 | reject batch |
| R03 | uniqueness | no `vehicle_id` twice across loaded batches (first filed wins) | critical | 0 | drop the later copy, ask for replace semantics |
| R04 | completeness | `mass_kg` not null | major | 1 % | query Member State |
| R05 | range | 500 <= `mass_kg` <= 3,500 | major | 1 % | check unit (tonnes vs kg), correct after confirmation |
| R06 | range | 20 <= `power_kw` <= 800 | major | 1 % | check unit (W vs kW) |
| R07 | range | 0 <= `co2_wltp_gkm` <= 500 | major | 1 % | quarantine, query Member State |
| R08 | consistency | petrol, diesel, hybrid, LPG/gas => CO2 > 0 | warning | - | quarantine the CO2 value |
| R09 | consistency | BEV => CO2 = 0 and electric range present | major | 1 % | query Member State |
| R10 | domain | energy code valid in the code list version in force at registration | major | 1 % | apply the documented crosswalk after confirmation |
| R11 | timeliness | `filed_at` <= deadline (28 Feb of the following year) | critical | 0 | not loaded; queued for the revision cycle |
| R12 | completeness | declared rows = rows received | major | 0 | query Member State before sign-off |

## Corrections

Every automatic correction is logged in table `corrections` (batch, rule, correction, rows affected):
mass in tonnes x1000 (R05), power in W /1000 when the result is in range (R06), retired code mapped through the
crosswalk (R10), identifier upper-cased (R01). A correction is applied only to a pattern that is unambiguous; anything
else is quarantined, never guessed.

## Public reference data

Eurostat values carry flags (`i` imputed, `p` provisional, `e` estimated, `b` break in series). They are split from the
value at staging and shown next to every reconciliation gap. The JSON API and the bulk TSV file are compared cell by
cell at each load (`recon_eurostat_sources`).
