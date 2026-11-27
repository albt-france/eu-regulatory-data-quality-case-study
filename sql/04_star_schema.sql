-- 04 STAR SCHEMA (M6): one fact, five conformed dimensions. Loaded in Power BI (powerbi/EU_Regulatory_Data.pbip).
-- Grain of fact_registration: batch x month x energy group x manufacturer (aggregated from vehicles_validated).
-- Additive columns only (sums and counts), so averages are always re-weighted correctly (sum / count).

CREATE OR REPLACE TABLE dim_date AS
SELECT CAST(strftime(d, '%Y%m') AS INTEGER) AS date_key, d AS month_start, year(d) AS year, month(d) AS month,
       strftime(d, '%b') AS month_name, 'Q' || quarter(d) AS quarter
FROM range(DATE '2023-01-01', DATE '2026-01-01', INTERVAL 1 MONTH) t(d);

CREATE OR REPLACE TABLE dim_country AS
SELECT ROW_NUMBER() OVER (ORDER BY iso2) AS country_key, iso2, country_name, region FROM ref_country;

CREATE OR REPLACE TABLE dim_energy AS
SELECT * FROM (VALUES
    (1, 'PETROL', 'Petrol (excl. hybrids)', 'Fossil', TRUE),
    (2, 'DIESEL', 'Diesel (excl. hybrids)', 'Fossil', TRUE),
    (3, 'HEV', 'Hybrid electric', 'Electrified', TRUE),
    (4, 'PHEV', 'Plug-in hybrid', 'Electrified', FALSE),
    (5, 'BEV', 'Battery electric', 'Electrified', FALSE),
    (6, 'OTHER', 'Other (LPG, gas, hydrogen...)', 'Fossil', TRUE)) t(energy_key, energy_group, energy_label, energy_family, is_non_plugin);

CREATE OR REPLACE TABLE dim_manufacturer AS
SELECT ROW_NUMBER() OVER (ORDER BY manufacturer_id) AS manufacturer_key, manufacturer_id, group_id
FROM stg_manufacturers;

CREATE OR REPLACE TABLE dim_batch AS
SELECT ROW_NUMBER() OVER (ORDER BY batch_id) AS batch_key, batch_id, country, year, period_month, version,
       channel, filed_at, deadline, status, failed
FROM batch_status;

CREATE OR REPLACE TABLE fact_registration AS
SELECT CAST(v.year * 100 + v.reg_month AS INTEGER) AS date_key,
       c.country_key, e.energy_key, m.manufacturer_key, b.batch_key,
       COUNT(*)                                   AS vehicles,
       COUNT(*) * getvariable('scale')            AS registrations,
       SUM(v.co2_wltp_gkm)                        AS co2_sum,
       COUNT(v.co2_wltp_gkm)                      AS co2_n,
       SUM(v.mass_kg)                             AS mass_sum,
       COUNT(v.mass_kg)                           AS mass_n
FROM vehicles_validated v
JOIN dim_country c ON c.iso2 = v.country
JOIN dim_energy e ON e.energy_group = v.energy_group
JOIN dim_manufacturer m USING (manufacturer_id)
JOIN dim_batch b USING (batch_id)
GROUP BY ALL;
