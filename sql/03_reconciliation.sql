-- 03 RECONCILIATION (M5): simulated submissions (x scale) <-> Eurostat, by country x year x energy group.
-- Tolerance: |gap| <= 3 % of Eurostat OR |gap| <= 200 registrations (absolute floor for very small cells).
-- Three layers, so every difference can be traced to a pipeline step (lineage):
--   naive     = every batch received on time appended as is, unknown codes -> OTHER
--   validated = duplicates removed, crosswalk applied, late batches not loaded
--   revised   = validated + late batches loaded in the revision cycle
-- Scale: 1 simulated record = getvariable('scale') registrations.

-- 0. Source-to-source check: the Eurostat API (JSON) and the bulk file (TSV) must agree cell by cell.
CREATE OR REPLACE TABLE recon_eurostat_sources AS
SELECT COUNT(*)                                                                   AS cells_compared,
       COUNT(*) FILTER (WHERE j.value IS DISTINCT FROM t.value)                   AS value_mismatches,
       COUNT(*) FILTER (WHERE COALESCE(j.flag, '') <> COALESCE(t.flag, ''))       AS flag_mismatches,
       COUNT(*) FILTER (WHERE j.value IS NULL)                                    AS missing_in_json
FROM stg_eurostat_tsv t
LEFT JOIN stg_eurostat j USING (mot_nrg, geo, year)
WHERE t.value IS NOT NULL;

CREATE OR REPLACE TABLE recon_layers AS
WITH naive AS (
    SELECT v.country, v.year, v.naive_energy AS energy_group, COUNT(*) AS records
    FROM stg_vehicles v JOIN stg_submissions s USING (batch_id)
    WHERE s.filed_at <= s.deadline
    GROUP BY ALL
), validated AS (
    SELECT country, year, energy_group, COUNT(*) AS records FROM vehicles_validated GROUP BY ALL
), late AS (
    SELECT v.country, v.year, v.energy_group, COUNT(*) AS records
    FROM stg_vehicles v JOIN stg_submissions s USING (batch_id)
    WHERE s.filed_at > s.deadline
    GROUP BY ALL
), revised AS (
    SELECT country, year, energy_group, SUM(records) AS records
    FROM (SELECT * FROM validated UNION ALL SELECT * FROM late) GROUP BY ALL
)
SELECT 'naive' AS layer, * FROM naive
UNION ALL SELECT 'validated', * FROM validated
UNION ALL SELECT 'revised', * FROM revised;

-- Energy-level reconciliation
CREATE OR REPLACE TABLE reconciliation_energy AS
WITH grid AS (
    SELECT l.layer, e.country, e.year, e.energy_group, e.eurostat_registrations, e.eurostat_flag
    FROM stg_eurostat_energy e CROSS JOIN (SELECT DISTINCT layer FROM recon_layers) l
)
SELECT g.layer, g.country, g.year, g.energy_group,
       COALESCE(r.records, 0) * getvariable('scale')                  AS submitted_scaled,
       g.eurostat_registrations,
       COALESCE(r.records, 0) * getvariable('scale') - g.eurostat_registrations AS gap,
       (COALESCE(r.records, 0) * getvariable('scale') - g.eurostat_registrations)
           / NULLIF(g.eurostat_registrations, 0)                      AS gap_pct,
       g.eurostat_flag
FROM grid g
LEFT JOIN recon_layers r USING (layer, country, year, energy_group);

-- Country x year reconciliation with status
CREATE OR REPLACE TABLE reconciliation AS
SELECT layer, country, year,
       SUM(submitted_scaled) AS submitted_scaled,
       SUM(eurostat_registrations) AS eurostat_registrations,
       SUM(gap) AS gap,
       SUM(gap) / SUM(eurostat_registrations) AS gap_pct,
       string_agg(DISTINCT eurostat_flag, '') FILTER (WHERE eurostat_flag IS NOT NULL) AS eurostat_flags,
       CASE WHEN ABS(SUM(gap) / SUM(eurostat_registrations)) <= 0.03 OR ABS(SUM(gap)) <= 200
            THEN 'within_tolerance' ELSE 'outside_tolerance' END AS status
FROM reconciliation_energy
GROUP BY layer, country, year;

-- Energy-level status (a country can match in total but not by energy: code list change)
CREATE OR REPLACE TABLE reconciliation_energy_status AS
SELECT *, CASE WHEN ABS(gap_pct) <= 0.03 OR ABS(gap) <= 200 THEN 'within_tolerance' ELSE 'outside_tolerance' END AS status
FROM reconciliation_energy;

-- Escalation list: what is outside tolerance after validation, and the traced cause
CREATE OR REPLACE TABLE recon_escalation AS
SELECT r.country, r.year, r.gap, r.gap_pct, r.eurostat_flags,
       (SELECT string_agg(b.batch_id, ', ') FROM batch_status b
         WHERE b.country = r.country AND b.year = r.year AND b.status = 'excluded_late') AS late_batches,
       rv.status AS status_after_revision
FROM reconciliation r
JOIN reconciliation rv ON rv.layer = 'revised' AND rv.country = r.country AND rv.year = r.year
WHERE r.layer = 'validated' AND r.status = 'outside_tolerance';

-- Published summary
CREATE OR REPLACE TABLE pub_reconciliation_summary AS
SELECT layer,
       COUNT(*) AS country_years,
       COUNT(*) FILTER (WHERE status = 'within_tolerance') AS within_tolerance,
       COUNT(*) FILTER (WHERE status = 'outside_tolerance') AS outside_tolerance
FROM reconciliation GROUP BY layer;
