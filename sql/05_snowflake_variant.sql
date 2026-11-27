-- 05 SNOWFLAKE VARIANT (M6): the same fact, with normalised dimensions
--   manufacturer -> group, country -> region, energy -> energy family.
-- Then the same business question is answered on both models and the results compared.

CREATE OR REPLACE TABLE sf_dim_group AS
SELECT ROW_NUMBER() OVER (ORDER BY group_id) AS group_key, group_id FROM (SELECT DISTINCT group_id FROM dim_manufacturer);

CREATE OR REPLACE TABLE sf_dim_manufacturer AS
SELECT m.manufacturer_key, m.manufacturer_id, g.group_key FROM dim_manufacturer m JOIN sf_dim_group g USING (group_id);

CREATE OR REPLACE TABLE sf_dim_region AS
SELECT ROW_NUMBER() OVER (ORDER BY region) AS region_key, region FROM (SELECT DISTINCT region FROM dim_country);

CREATE OR REPLACE TABLE sf_dim_country AS
SELECT c.country_key, c.iso2, c.country_name, r.region_key FROM dim_country c JOIN sf_dim_region r USING (region);

CREATE OR REPLACE TABLE sf_dim_energy_family AS
SELECT ROW_NUMBER() OVER (ORDER BY energy_family) AS family_key, energy_family FROM (SELECT DISTINCT energy_family FROM dim_energy);

CREATE OR REPLACE TABLE sf_dim_energy AS
SELECT e.energy_key, e.energy_group, e.energy_label, f.family_key, e.is_non_plugin
FROM dim_energy e JOIN sf_dim_energy_family f USING (energy_family);

-- Same question on both models: share of electrified registrations by region and manufacturer group, 2025
CREATE OR REPLACE TABLE star_answer AS
SELECT c.region, m.group_id, SUM(f.registrations) AS registrations,
       ROUND(SUM(f.registrations) FILTER (WHERE e.energy_family = 'Electrified') / SUM(f.registrations), 6) AS electrified_share
FROM fact_registration f
JOIN dim_country c USING (country_key)
JOIN dim_manufacturer m USING (manufacturer_key)
JOIN dim_energy e USING (energy_key)
JOIN dim_date d USING (date_key)
WHERE d.year = 2025
GROUP BY ALL;

CREATE OR REPLACE TABLE snowflake_answer AS
SELECT r.region, g.group_id, SUM(f.registrations) AS registrations,
       ROUND(SUM(f.registrations) FILTER (WHERE ef.energy_family = 'Electrified') / SUM(f.registrations), 6) AS electrified_share
FROM fact_registration f
JOIN sf_dim_country c USING (country_key)
JOIN sf_dim_region r USING (region_key)
JOIN sf_dim_manufacturer m USING (manufacturer_key)
JOIN sf_dim_group g USING (group_key)
JOIN sf_dim_energy e USING (energy_key)
JOIN sf_dim_energy_family ef USING (family_key)
JOIN dim_date d USING (date_key)
WHERE d.year = 2025
GROUP BY ALL;

CREATE OR REPLACE TABLE model_comparison AS
SELECT 'star' AS model, 5 AS dimension_tables, 4 AS joins_for_question,
       (SELECT COUNT(*) FROM star_answer) AS result_rows,
       (SELECT COUNT(*) FROM (SELECT * FROM star_answer EXCEPT SELECT * FROM snowflake_answer)) AS rows_different
UNION ALL
SELECT 'snowflake', 8, 7,
       (SELECT COUNT(*) FROM snowflake_answer),
       (SELECT COUNT(*) FROM (SELECT * FROM snowflake_answer EXCEPT SELECT * FROM star_answer));
