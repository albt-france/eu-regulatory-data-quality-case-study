-- 06 ANALYSIS (M2): trends, shares, registration-weighted CO2, segment analysis, seasonality.
-- pub_* tables feed the dashboard, the PDF and Power BI; none shows a vehicle count between 1 and 4.

-- PUBLIC DATA: EU27 trend as published by Eurostat (road_eqr_carpda), 2013-2025
CREATE OR REPLACE TABLE pub_eu_trend AS
SELECT year,
       MAX(value) FILTER (WHERE mot_nrg = 'TOTAL') AS new_cars,
       MAX(value) FILTER (WHERE mot_nrg = 'ELC')   AS bev,
       MAX(value) FILTER (WHERE mot_nrg = 'ELC') / MAX(value) FILTER (WHERE mot_nrg = 'TOTAL') AS bev_share,
       (MAX(value) FILTER (WHERE mot_nrg = 'ELC_PET_PI') + MAX(value) FILTER (WHERE mot_nrg = 'ELC_DIE_PI'))
           / MAX(value) FILTER (WHERE mot_nrg = 'TOTAL') AS phev_share
FROM stg_eurostat WHERE geo = 'EU27_2020' GROUP BY year ORDER BY year;

-- PUBLIC DATA: country x year, with Eurostat flags
CREATE OR REPLACE TABLE pub_country_public AS
SELECT t.geo AS country, t.year, t.value AS new_cars, b.value AS bev, b.value / t.value AS bev_share,
       NULLIF(CASE WHEN t.flag = b.flag THEN t.flag ELSE concat_ws('', t.flag, b.flag) END, '') AS flags
FROM stg_eurostat t JOIN stg_eurostat b ON b.geo = t.geo AND b.year = t.year AND b.mot_nrg = 'ELC'
WHERE t.mot_nrg = 'TOTAL' AND t.geo IN (SELECT iso2 FROM ref_country) AND t.year BETWEEN 2023 AND 2025;

-- PUBLIC DATA: energy mix 2025 by country (input of the k-means clustering)
CREATE OR REPLACE TABLE an_country_mix_2025 AS
PIVOT (SELECT country, energy_group, eurostat_registrations / SUM(eurostat_registrations) OVER (PARTITION BY country) AS share
       FROM stg_eurostat_energy WHERE year = 2025)
ON energy_group USING SUM(share) GROUP BY country;

-- Flag statistics on the full Eurostat table (validation of the public source)
CREATE OR REPLACE TABLE pub_eurostat_flags AS
SELECT COALESCE(flag, '(none)') AS flag, COUNT(*) AS cells,
       COUNT(*) FILTER (WHERE geo IN (SELECT iso2 FROM ref_country) AND year BETWEEN 2023 AND 2025) AS cells_eu27_2023_2025
FROM stg_eurostat_tsv WHERE value IS NOT NULL GROUP BY ALL ORDER BY cells DESC;

-- SIMULATED: registration-weighted average CO2 (sum of CO2 / number of valid CO2 values)
CREATE OR REPLACE TABLE pub_co2_country_year AS
SELECT c.iso2 AS country, d.year,
       SUM(f.registrations) AS registrations,
       SUM(f.co2_sum) / SUM(f.co2_n) AS avg_co2_all,
       SUM(f.co2_sum) FILTER (WHERE e.is_non_plugin) / SUM(f.co2_n) FILTER (WHERE e.is_non_plugin) AS avg_co2_non_plugin,
       SUM(f.registrations) FILTER (WHERE e.energy_group = 'BEV') / SUM(f.registrations) AS bev_share,
       SUM(f.registrations) FILTER (WHERE e.energy_group = 'PHEV') / SUM(f.registrations) AS phev_share
FROM fact_registration f JOIN dim_country c USING (country_key) JOIN dim_energy e USING (energy_key) JOIN dim_date d USING (date_key)
GROUP BY ALL;

-- SIMULATED: Simpson's paradox scan. Non-plug-in cars, four mass segments.
CREATE OR REPLACE TABLE an_segment_co2 AS
SELECT country, year,
       CASE WHEN mass_kg < 1200 THEN '1: <1200 kg' WHEN mass_kg < 1500 THEN '2: 1200-1499 kg'
            WHEN mass_kg < 1800 THEN '3: 1500-1799 kg' ELSE '4: 1800+ kg' END AS mass_segment,
       COUNT(*) AS vehicles, AVG(co2_wltp_gkm) AS avg_co2
FROM vehicles_validated
WHERE energy_group IN ('PETROL', 'DIESEL', 'HEV', 'OTHER') AND co2_wltp_gkm IS NOT NULL AND mass_kg IS NOT NULL
GROUP BY ALL;

CREATE OR REPLACE TABLE an_simpson_scan AS
WITH seg AS (
    SELECT a.country, a.mass_segment, a.avg_co2 AS co2_2024, b.avg_co2 AS co2_2025,
           a.vehicles AS n_2024, b.vehicles AS n_2025
    FROM an_segment_co2 a JOIN an_segment_co2 b ON b.country = a.country AND b.mass_segment = a.mass_segment
    WHERE a.year = 2024 AND b.year = 2025
), overall AS (
    SELECT country,
           SUM(avg_co2 * vehicles) FILTER (WHERE year = 2024) / SUM(vehicles) FILTER (WHERE year = 2024) AS co2_2024,
           SUM(avg_co2 * vehicles) FILTER (WHERE year = 2025) / SUM(vehicles) FILTER (WHERE year = 2025) AS co2_2025
    FROM an_segment_co2 GROUP BY country
)
SELECT o.country, o.co2_2024, o.co2_2025, o.co2_2025 - o.co2_2024 AS overall_change,
       BOOL_AND(s.co2_2025 < s.co2_2024) AS every_segment_down,
       (o.co2_2025 > o.co2_2024) AND BOOL_AND(s.co2_2025 < s.co2_2024) AS simpson
FROM overall o JOIN seg s USING (country) GROUP BY o.country, o.co2_2024, o.co2_2025;

CREATE OR REPLACE TABLE pub_simpson_detail AS
SELECT s.country, s.year, s.mass_segment, s.vehicles * getvariable('scale') AS registrations,
       s.vehicles / SUM(s.vehicles) OVER (PARTITION BY s.country, s.year) AS segment_share, s.avg_co2
FROM an_segment_co2 s JOIN an_simpson_scan x USING (country)
WHERE x.simpson AND s.year IN (2024, 2025);

-- SIMULATED: monthly registrations, month-on-month vs year-on-year alerts (false-signal test)
CREATE OR REPLACE TABLE an_monthly AS
WITH m AS (
    SELECT c.iso2 AS country, d.year, d.month, SUM(f.registrations) AS registrations
    FROM fact_registration f JOIN dim_country c USING (country_key) JOIN dim_date d USING (date_key)
    GROUP BY ALL
), grid AS (
    SELECT c.iso2 AS country, d.year, d.month FROM dim_country c CROSS JOIN dim_date d
)
SELECT g.country, g.year, g.month, COALESCE(m.registrations, 0) AS registrations,
       COALESCE(m.registrations, 0) / NULLIF(LAG(COALESCE(m.registrations, 0)) OVER (PARTITION BY g.country ORDER BY g.year, g.month), 0) - 1 AS mom_change,
       COALESCE(m.registrations, 0) / NULLIF(LAG(COALESCE(m.registrations, 0), 12) OVER (PARTITION BY g.country ORDER BY g.year, g.month), 0) - 1 AS yoy_change
FROM grid g LEFT JOIN m USING (country, year, month);

CREATE OR REPLACE TABLE pub_alerts_by_month AS
SELECT month,
       COUNT(*) FILTER (WHERE mom_change < -0.25) AS naive_mom_alerts,
       COUNT(*) FILTER (WHERE yoy_change < -0.25) AS yoy_alerts,
       COUNT(*) AS country_months
FROM an_monthly GROUP BY month ORDER BY month;

CREATE OR REPLACE TABLE pub_eu_monthly AS
SELECT year, month, SUM(registrations) AS registrations FROM an_monthly GROUP BY ALL ORDER BY year, month;

-- SIMULATED: batch features for the "lot at risk" classifier (known at intake) + target + leakage column
CREATE OR REPLACE TABLE an_lot_features AS
WITH b AS (
    SELECT bs.*, date_diff('day', last_day(make_date(bs.year, bs.period_month, 1)), bs.filed_at) AS lag_days
    FROM batch_status bs
), prior AS (
    SELECT country, year + 1 AS year, AVG(CAST(failed AS INTEGER)) AS prior_year_fail_rate FROM b GROUP BY ALL
)
SELECT b.batch_id, b.country, b.year, b.period_month, b.channel, b.version,
       LN(b.declared_rows) AS log_declared_rows, b.lag_days,
       COALESCE(p.prior_year_fail_rate, (SELECT AVG(CAST(failed AS INTEGER)) FROM b WHERE year = 2023)) AS prior_year_fail_rate,
       CAST(b.failed AS INTEGER) AS failed,
       COALESCE(r.correction_round, 0) AS correction_round   -- LEAKAGE: known only after the review
FROM b LEFT JOIN prior p USING (country, year) LEFT JOIN stg_review_log r USING (batch_id);

-- SIMULATED vs PUBLIC by energy group. Small-cell rule: when either side rests on 1-4 records,
-- both values are suppressed (shown as '<5'), like the Eurostat confidentiality convention.
CREATE OR REPLACE TABLE pub_country_energy AS
SELECT layer, country, year, energy_group,
       CASE WHEN small THEN NULL ELSE submitted_scaled END AS submitted_scaled,
       CASE WHEN small THEN NULL ELSE eurostat_registrations END AS eurostat_registrations,
       CASE WHEN small THEN NULL ELSE gap END AS gap,
       CASE WHEN small THEN NULL ELSE gap_pct END AS gap_pct,
       status, small AS suppressed
FROM (SELECT *, (submitted_scaled / getvariable('scale') BETWEEN 1 AND 4)
                OR (eurostat_registrations BETWEEN 1 AND 4) AS small
      FROM reconciliation_energy_status);
