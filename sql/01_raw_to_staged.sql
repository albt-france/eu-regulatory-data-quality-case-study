-- 01 RAW -> STAGED (M1: collect, clean, integrate heterogeneous sources)
-- Sources: Eurostat JSON-stat (parsed in Python, registered as raw_eurostat_json), Eurostat SDMX TSV with
-- glued flags, simulated submissions (CSV batches, Parquet vehicle files, JSON code lists).
-- Every staged table carries lineage columns: source, extracted_at, load_batch_id.
-- Variables set by src/run_sql.py: estat_json_at, estat_tsv_at.

-- 1. Eurostat JSON (API) -------------------------------------------------------------------------
CREATE OR REPLACE TABLE stg_eurostat AS
SELECT mot_nrg,
       geo,
       CAST(year AS INTEGER)              AS year,
       CAST(value AS DOUBLE)              AS value,
       NULLIF(flag, '')                   AS flag,
       'eurostat:road_eqr_carpda:json'    AS source,
       CAST(getvariable('estat_json_at') AS TIMESTAMP) AS extracted_at,
       'ESTAT-CARPDA-' || strftime(CAST(getvariable('estat_json_at') AS TIMESTAMP), '%Y%m%d') AS load_batch_id
FROM raw_eurostat_json;

-- 2. Eurostat bulk TSV: wide years -> long; ':' = missing; flags (p, e, i, b) split from the value ----
CREATE OR REPLACE TABLE stg_eurostat_tsv AS
WITH raw AS (
    SELECT * RENAME ("freq,unit,mot_nrg,geo\TIME_PERIOD" AS dims)
    FROM read_csv('data/raw/eurostat_road_eqr_carpda.tsv.gz', delim = '\t', header = true, all_varchar = true)
), long AS (
    UNPIVOT raw ON COLUMNS(* EXCLUDE (dims)) INTO NAME period VALUE cell
)
SELECT split_part(dims, ',', 3)                                         AS mot_nrg,
       split_part(dims, ',', 4)                                         AS geo,
       CAST(trim(period) AS INTEGER)                                    AS year,
       TRY_CAST(regexp_extract(cell, '^\s*([0-9.]+)', 1) AS DOUBLE)     AS value,
       NULLIF(trim(regexp_replace(cell, '[0-9.:\s]', '', 'g')), '')     AS flag,
       'eurostat:road_eqr_carpda:tsv'                                   AS source,
       CAST(getvariable('estat_tsv_at') AS TIMESTAMP)                   AS extracted_at,
       'ESTAT-CARPDA-TSV-' || strftime(CAST(getvariable('estat_tsv_at') AS TIMESTAMP), '%Y%m%d') AS load_batch_id
FROM long;

-- 3. Eurostat -> model energy groups (EU27, 2023-2025). Hybrid categories overlap with PET/DIE in
--    Eurostat, so petrol and diesel use the "excluding hybrids" codes; OTHER = TOTAL - the five groups.
CREATE OR REPLACE TABLE map_eurostat_energy AS
SELECT * FROM (VALUES
    ('PET_X_HYB', 'PETROL'), ('DIE_X_HYB', 'DIESEL'), ('ELC_PET_HYB', 'HEV'), ('ELC_DIE_HYB', 'HEV'),
    ('ELC_PET_PI', 'PHEV'), ('ELC_DIE_PI', 'PHEV'), ('ELC', 'BEV')) t(mot_nrg, energy_group);

CREATE OR REPLACE TABLE ref_country AS
SELECT * FROM (VALUES
    ('BE','Belgium','Western'),('BG','Bulgaria','Eastern'),('CZ','Czechia','Eastern'),('DK','Denmark','Northern'),
    ('DE','Germany','Western'),('EE','Estonia','Northern'),('IE','Ireland','Northern'),('EL','Greece','Southern'),
    ('ES','Spain','Southern'),('FR','France','Western'),('HR','Croatia','Southern'),('IT','Italy','Southern'),
    ('CY','Cyprus','Southern'),('LV','Latvia','Northern'),('LT','Lithuania','Northern'),('LU','Luxembourg','Western'),
    ('HU','Hungary','Eastern'),('MT','Malta','Southern'),('NL','Netherlands','Western'),('AT','Austria','Western'),
    ('PL','Poland','Eastern'),('PT','Portugal','Southern'),('RO','Romania','Eastern'),('SI','Slovenia','Southern'),
    ('SK','Slovakia','Eastern'),('FI','Finland','Northern'),('SE','Sweden','Northern')) t(iso2, country_name, region);

CREATE OR REPLACE TABLE stg_eurostat_energy AS
WITH base AS (
    SELECT e.geo AS country, e.year, m.energy_group, SUM(e.value) AS value,
           string_agg(DISTINCT e.flag, '') FILTER (WHERE e.flag IS NOT NULL) AS flag
    FROM stg_eurostat e JOIN map_eurostat_energy m USING (mot_nrg)
    WHERE e.geo IN (SELECT iso2 FROM ref_country) AND e.year BETWEEN 2023 AND 2025
    GROUP BY ALL
), tot AS (
    SELECT geo AS country, year, value AS total, flag
    FROM stg_eurostat
    WHERE mot_nrg = 'TOTAL' AND geo IN (SELECT iso2 FROM ref_country) AND year BETWEEN 2023 AND 2025
)
SELECT country, year, energy_group, value AS eurostat_registrations, flag AS eurostat_flag FROM base
UNION ALL
SELECT t.country, t.year, 'OTHER', t.total - SUM(b.value), t.flag
FROM tot t JOIN base b USING (country, year)
GROUP BY t.country, t.year, t.total, t.flag;

-- 4. Simulated submissions (SIMULATED) -------------------------------------------------------------
CREATE OR REPLACE TABLE stg_submissions AS
SELECT batch_id, country, CAST(year AS INTEGER) AS year, CAST(period_month AS INTEGER) AS period_month,
       CAST(seq AS INTEGER) AS seq, CAST(version AS INTEGER) AS version, NULLIF(replaces_batch, '') AS replaces_batch,
       channel, CAST(filed_at AS DATE) AS filed_at, CAST(deadline AS DATE) AS deadline,
       CAST(declared_rows AS INTEGER) AS declared_rows,
       'simulated:submissions.csv' AS source, current_timestamp AS extracted_at, 'LOAD-' || strftime(current_date, '%Y%m%d') AS load_batch_id
FROM read_csv('data/simulated/submissions.csv', header = true, all_varchar = true);

CREATE OR REPLACE TABLE stg_code_list AS
WITH v AS (SELECT unnest(versions) AS v FROM read_json_auto('data/simulated/code_lists.json')),
     c AS (SELECT v.version AS version, CAST(v.valid_from AS DATE) AS valid_from,
                  CAST(COALESCE(v.valid_to, '9999-12-31') AS DATE) AS valid_to, unnest(v.codes) AS c FROM v)
SELECT version, valid_from, valid_to, c.code AS code, c.label AS label, c."group" AS energy_group FROM c;

CREATE OR REPLACE TABLE stg_crosswalk AS
SELECT x.from_version, x.from_code, x.to_version, x.to_group AS energy_group, x.note
FROM (SELECT unnest(crosswalk) AS x FROM read_json_auto('data/simulated/code_lists.json'));

CREATE OR REPLACE TABLE stg_validation_rules AS
SELECT * FROM read_csv('data/simulated/validation_rules.csv', header = true);

CREATE OR REPLACE TABLE stg_review_log AS
SELECT * FROM read_csv('data/simulated/review_log.csv', header = true);

CREATE OR REPLACE TABLE stg_manufacturers AS
SELECT * FROM read_csv('data/simulated/manufacturers.csv', header = true);

-- Vehicle records: typed, codes trimmed/upper-cased, energy group resolved against the code list valid
-- for the registration year. naive_energy = what a pipeline without lineage does (unknown code -> OTHER).
CREATE OR REPLACE TABLE stg_vehicles AS
SELECT v.vehicle_id, v.batch_id, CAST(v.year AS INTEGER) AS year, v.country, CAST(v.reg_month AS INTEGER) AS reg_month,
       v.manufacturer_id, upper(trim(v.energy_code)) AS energy_code,
       v.mass_kg, v.power_kw, v.co2_wltp_gkm, v.electric_range_km,
       cl.energy_group                                  AS energy_valid,      -- NULL when code not valid that year
       COALESCE(cl.energy_group, 'OTHER')               AS naive_energy,
       COALESCE(cl.energy_group, xw.energy_group)       AS energy_group,      -- with documented crosswalk
       'simulated:vehicles.parquet'                     AS source,
       'LOAD-' || strftime(current_date, '%Y%m%d')      AS load_batch_id
FROM read_parquet('data/simulated/vehicles/*/*/*.parquet', hive_partitioning = true) v
LEFT JOIN stg_code_list cl
       ON cl.code = upper(trim(v.energy_code))
      AND make_date(CAST(v.year AS INTEGER), 1, 1) BETWEEN cl.valid_from AND cl.valid_to
LEFT JOIN stg_crosswalk xw ON xw.from_code = upper(trim(v.energy_code));
