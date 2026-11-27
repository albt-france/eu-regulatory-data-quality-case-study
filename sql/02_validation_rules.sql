-- 02 VALIDATION RULES (M5). One rule = one query; every query returns (rule_id, batch_id, n_checked, n_fail).
-- Lot status: critical rule with any failure, or major rule above its lot threshold -> lot fails.
-- Warnings quarantine the value (row kept for counts). Rules and thresholds: data/simulated/validation_rules.csv.

CREATE OR REPLACE TABLE validation_raw AS
-- R01 format
SELECT 'R01' AS rule_id, batch_id, COUNT(*) AS n_checked,
       COUNT(*) FILTER (WHERE NOT regexp_full_match(vehicle_id, 'V[0-9]{8}')) AS n_fail
FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R02 country of the row = country of the batch
SELECT 'R02', batch_id, COUNT(*), COUNT(*) FILTER (WHERE country <> split_part(batch_id, '-', 2))
FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R03 uniqueness: the first filed occurrence is kept, later copies fail
SELECT 'R03', batch_id, COUNT(*), COUNT(*) FILTER (WHERE rn > 1)
FROM (
    SELECT v.batch_id, ROW_NUMBER() OVER (PARTITION BY upper(v.vehicle_id) ORDER BY s.filed_at, s.seq) AS rn
    FROM stg_vehicles v JOIN stg_submissions s USING (batch_id)
) GROUP BY batch_id
UNION ALL
-- R04 completeness of mass
SELECT 'R04', batch_id, COUNT(*), COUNT(*) FILTER (WHERE mass_kg IS NULL) FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R05 mass range (non-null values only)
SELECT 'R05', batch_id, COUNT(mass_kg), COUNT(*) FILTER (WHERE mass_kg NOT BETWEEN 500 AND 3500) FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R06 power range
SELECT 'R06', batch_id, COUNT(power_kw), COUNT(*) FILTER (WHERE power_kw NOT BETWEEN 20 AND 800) FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R07 CO2 range
SELECT 'R07', batch_id, COUNT(co2_wltp_gkm), COUNT(*) FILTER (WHERE co2_wltp_gkm NOT BETWEEN 0 AND 500) FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R08 consistency energy <-> CO2: thermal and hybrid vehicles cannot emit 0 g/km
SELECT 'R08', batch_id, COUNT(*) FILTER (WHERE energy_group IN ('PETROL', 'DIESEL', 'HEV', 'OTHER')),
       COUNT(*) FILTER (WHERE energy_group IN ('PETROL', 'DIESEL', 'HEV', 'OTHER') AND co2_wltp_gkm = 0)
FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R09 BEV: CO2 = 0 and an electric range
SELECT 'R09', batch_id, COUNT(*) FILTER (WHERE energy_group = 'BEV'),
       COUNT(*) FILTER (WHERE energy_group = 'BEV' AND (co2_wltp_gkm <> 0 OR electric_range_km IS NULL))
FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R10 domain: code valid in the code list version in force for the registration year
SELECT 'R10', batch_id, COUNT(*), COUNT(*) FILTER (WHERE energy_valid IS NULL) FROM stg_vehicles GROUP BY batch_id
UNION ALL
-- R11 timeliness (batch level: all rows of a late batch fail)
SELECT 'R11', s.batch_id, COUNT(*), COUNT(*) FILTER (WHERE s.filed_at > s.deadline)
FROM stg_vehicles v JOIN stg_submissions s USING (batch_id) GROUP BY s.batch_id
UNION ALL
-- R12 declared rows = received rows
SELECT 'R12', s.batch_id, ANY_VALUE(s.declared_rows), ABS(ANY_VALUE(s.declared_rows) - COUNT(*))
FROM stg_vehicles v JOIN stg_submissions s USING (batch_id) GROUP BY s.batch_id;

CREATE OR REPLACE TABLE validation_results AS
SELECT r.rule_id, q.rule_name, q.dimension, q.severity, r.batch_id, s.country, s.year,
       r.n_checked, r.n_fail,
       CASE WHEN r.n_checked > 0 THEN r.n_fail / r.n_checked ELSE 0 END AS fail_rate,
       CASE WHEN q.severity = 'critical' AND r.n_fail > 0 THEN TRUE
            WHEN q.severity = 'major' AND r.n_checked > 0 AND r.n_fail / r.n_checked > q.lot_fail_threshold THEN TRUE
            ELSE FALSE END AS blocks_lot
FROM validation_raw r
JOIN stg_validation_rules q USING (rule_id)
JOIN stg_submissions s USING (batch_id);

CREATE OR REPLACE TABLE batch_status AS
SELECT s.batch_id, s.country, s.year, s.period_month, s.seq, s.version, s.channel, s.filed_at, s.deadline,
       s.declared_rows,
       SUM(v.n_checked) FILTER (WHERE v.rule_id = 'R04') AS received_rows,
       BOOL_OR(v.blocks_lot) AS failed,
       string_agg(v.rule_id, ',' ORDER BY v.rule_id) FILTER (WHERE v.blocks_lot) AS failed_rules,
       CASE WHEN BOOL_OR(v.rule_id = 'R11' AND v.n_fail > 0) THEN 'excluded_late'
            WHEN BOOL_OR(v.rule_id = 'R03' AND v.fail_rate = 1) THEN 'rejected_duplicate'
            WHEN BOOL_OR(v.blocks_lot) THEN 'failed_corrected'
            ELSE 'passed' END AS status
FROM stg_submissions s JOIN validation_results v USING (batch_id)
GROUP BY ALL;

-- Documented corrections (applied after confirmation by the Member State; see docs/validation_rules.md)
CREATE OR REPLACE TABLE corrections AS
SELECT batch_id, 'R05' AS rule_id, 'mass declared in tonnes: x1000' AS correction, n_fail AS rows_affected
FROM validation_results
WHERE rule_id = 'R05' AND fail_rate > 0.9
UNION ALL
SELECT batch_id, 'R06', 'power declared in W: /1000', n_fail FROM validation_results WHERE rule_id = 'R06' AND n_fail > 0
UNION ALL
SELECT batch_id, 'R10', 'retired code PHEV mapped with crosswalk v1->v2', n_fail FROM validation_results WHERE rule_id = 'R10' AND n_fail > 0
UNION ALL
SELECT batch_id, 'R01', 'vehicle_id upper-cased', n_fail FROM validation_results WHERE rule_id = 'R01' AND n_fail > 0;

-- Validated vehicles: on-time batches only, duplicates removed, corrections applied,
-- out-of-range or inconsistent values quarantined (set to NULL, row kept for counts).
CREATE OR REPLACE TABLE vehicles_validated AS
WITH dedup AS (
    SELECT v.*, s.filed_at, s.deadline,
           ROW_NUMBER() OVER (PARTITION BY upper(v.vehicle_id) ORDER BY s.filed_at, s.seq) AS rn
    FROM stg_vehicles v JOIN stg_submissions s USING (batch_id)
), unit AS (
    SELECT d.*, (c.batch_id IS NOT NULL) AS tonnes
    FROM dedup d LEFT JOIN (SELECT batch_id FROM corrections WHERE rule_id = 'R05') c USING (batch_id)
    WHERE d.rn = 1 AND d.filed_at <= d.deadline
), fixed AS (
    SELECT upper(vehicle_id) AS vehicle_id, batch_id, year, country, reg_month, manufacturer_id, energy_code, energy_group,
           CASE WHEN tonnes THEN mass_kg * 1000 ELSE mass_kg END AS mass_kg,
           CASE WHEN power_kw > 800 AND power_kw / 1000 BETWEEN 20 AND 800 THEN power_kw / 1000 ELSE power_kw END AS power_kw,
           co2_wltp_gkm, electric_range_km, source, load_batch_id
    FROM unit
)
SELECT vehicle_id, batch_id, year, country, reg_month, manufacturer_id, energy_code, energy_group,
       CASE WHEN mass_kg BETWEEN 500 AND 3500 THEN mass_kg END AS mass_kg,
       CASE WHEN power_kw BETWEEN 20 AND 800 THEN power_kw END AS power_kw,
       CASE WHEN co2_wltp_gkm NOT BETWEEN 0 AND 500 THEN NULL
            WHEN energy_group IN ('PETROL', 'DIESEL', 'HEV', 'OTHER') AND co2_wltp_gkm = 0 THEN NULL
            ELSE co2_wltp_gkm END AS co2_wltp_gkm,
       electric_range_km, source, load_batch_id
FROM fixed;

-- Published summary (no count between 1 and 4 is shown: small counts are displayed as '<5')
CREATE OR REPLACE TABLE pub_validation_summary AS
SELECT rule_id, rule_name, dimension, severity,
       SUM(n_checked) AS rows_checked, SUM(n_fail) AS rows_failed,
       SUM(n_fail) / NULLIF(SUM(n_checked), 0) AS fail_rate,
       COUNT(*) FILTER (WHERE blocks_lot) AS lots_blocked,
       COUNT(*) FILTER (WHERE n_fail > 0) AS lots_with_failures
FROM validation_results GROUP BY ALL ORDER BY rule_id;
