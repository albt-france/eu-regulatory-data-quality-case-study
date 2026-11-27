-- 99 TESTS: key uniqueness, model totals = validated totals, no published count between 1 and 4,
-- the 8 planted events found (including the false signal not raised and the leakage excluded).
-- Each row: test, passed, detail. src/run_sql.py tests exits with code 1 if any test fails.

SELECT 'dim keys unique' AS test,
       (SELECT COUNT(*) = COUNT(DISTINCT country_key) FROM dim_country)
   AND (SELECT COUNT(*) = COUNT(DISTINCT energy_key) FROM dim_energy)
   AND (SELECT COUNT(*) = COUNT(DISTINCT manufacturer_key) FROM dim_manufacturer)
   AND (SELECT COUNT(*) = COUNT(DISTINCT batch_key) FROM dim_batch)
   AND (SELECT COUNT(*) = COUNT(DISTINCT date_key) FROM dim_date) AS passed,
       'country, energy, manufacturer, batch, date' AS detail
UNION ALL
SELECT 'fact has no orphan key',
       (SELECT COUNT(*) FROM fact_registration f
          LEFT JOIN dim_country c USING (country_key) LEFT JOIN dim_energy e USING (energy_key)
          LEFT JOIN dim_manufacturer m USING (manufacturer_key) LEFT JOIN dim_batch b USING (batch_key)
          LEFT JOIN dim_date d USING (date_key)
         WHERE c.iso2 IS NULL OR e.energy_group IS NULL OR m.manufacturer_id IS NULL OR b.batch_id IS NULL OR d.year IS NULL) = 0,
       'all fact rows join to the five dimensions'
UNION ALL
SELECT 'model total = validated total',
       (SELECT SUM(vehicles) FROM fact_registration) = (SELECT COUNT(*) FROM vehicles_validated),
       'fact vehicles = ' || (SELECT SUM(vehicles) FROM fact_registration)
UNION ALL
SELECT 'model = validated by country-year',
       (SELECT COUNT(*) FROM (
            SELECT c.iso2 AS country, d.year, SUM(f.vehicles) AS n FROM fact_registration f
            JOIN dim_country c USING (country_key) JOIN dim_date d USING (date_key) GROUP BY ALL
            EXCEPT SELECT country, year, COUNT(*) FROM vehicles_validated GROUP BY ALL)) = 0,
       '81 country-years'
UNION ALL
SELECT 'star = snowflake answer', (SELECT SUM(rows_different) FROM model_comparison) = 0, 'same question, same result'
UNION ALL
SELECT 'Eurostat JSON = TSV', (SELECT value_mismatches + flag_mismatches + missing_in_json FROM recon_eurostat_sources) = 0,
       (SELECT cells_compared || ' cells compared' FROM recon_eurostat_sources)
UNION ALL
SELECT 'no published count between 1 and 4',
       (SELECT COUNT(*) FROM pub_validation_summary WHERE rows_failed BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_co2_country_year WHERE registrations / getvariable('scale') BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_simpson_detail WHERE registrations / getvariable('scale') BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_eu_monthly WHERE registrations / getvariable('scale') BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_country_energy WHERE submitted_scaled / getvariable('scale') BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_country_energy WHERE eurostat_registrations BETWEEN 1 AND 4) = 0
   AND (SELECT COUNT(*) FROM pub_country_public WHERE bev BETWEEN 1 AND 4 OR new_cars BETWEEN 1 AND 4) = 0,
       'pub_* tables (vehicle records)'
-- planted events ---------------------------------------------------------------------------------
UNION ALL
SELECT 'E1 duplicate resubmission found',
       (SELECT COUNT(*) FROM batch_status WHERE status = 'rejected_duplicate') = 1
   AND (SELECT COUNT(*) FROM reconciliation WHERE layer = 'naive' AND gap_pct > 0.03) = 1
   AND (SELECT COUNT(*) FROM reconciliation WHERE layer = 'validated' AND gap_pct > 0.03) = 0,
       (SELECT string_agg(batch_id, ',') FROM batch_status WHERE status = 'rejected_duplicate')
UNION ALL
SELECT 'E2 unit error found', (SELECT COUNT(*) FROM validation_results WHERE rule_id = 'R05' AND fail_rate > 0.9) = 1,
       (SELECT string_agg(batch_id, ',') FROM validation_results WHERE rule_id = 'R05' AND fail_rate > 0.9)
UNION ALL
SELECT 'E3 code list change traced',
       (SELECT COUNT(DISTINCT country || year) FROM validation_results WHERE rule_id = 'R10' AND n_fail > 0) = 1
   AND (SELECT MIN(gap_pct) FROM reconciliation_energy WHERE layer = 'naive' AND energy_group = 'PHEV') = -1
   AND (SELECT COUNT(*) FROM reconciliation_energy_status WHERE layer = 'revised' AND energy_group = 'PHEV' AND status = 'outside_tolerance') = 0,
       (SELECT string_agg(DISTINCT country || '-' || year, ',') FROM validation_results WHERE rule_id = 'R10' AND n_fail > 0)
UNION ALL
SELECT 'E4 late batches explain the gaps',
       (SELECT COUNT(*) FROM recon_escalation) = 2
   AND (SELECT COUNT(*) FROM recon_escalation WHERE late_batches IS NULL OR status_after_revision <> 'within_tolerance') = 0,
       (SELECT string_agg(country || '-' || year || ' ' || round(gap_pct * 100, 1) || '%', ', ') FROM recon_escalation)
UNION ALL
SELECT 'E5 Simpson paradox found', (SELECT COUNT(*) FROM an_simpson_scan WHERE simpson) = 1,
       (SELECT string_agg(country, ',') FROM an_simpson_scan WHERE simpson)
UNION ALL
SELECT 'E6 leakage detected and excluded',
       (SELECT value FROM ml_metrics WHERE metric = 'AUC with correction_round (leakage)') >= 0.99
   AND (SELECT value FROM ml_metrics WHERE metric = 'AUC (test 2025)') < 0.95
   AND (SELECT COUNT(*) FROM ml_classifier_coefs WHERE feature = 'correction_round') = 0,
       'AUC with leak ' || (SELECT round(value, 3) FROM ml_metrics WHERE metric = 'AUC with correction_round (leakage)')
UNION ALL
SELECT 'E7 CO2 = 0 on thermal cars quarantined',
       (SELECT fail_rate BETWEEN 0.002 AND 0.004 AND lots_blocked = 0 FROM pub_validation_summary WHERE rule_id = 'R08')
   AND (SELECT COUNT(*) FROM vehicles_validated WHERE energy_group IN ('PETROL','DIESEL','HEV','OTHER') AND co2_wltp_gkm = 0) = 0,
       (SELECT rows_failed || ' rows' FROM pub_validation_summary WHERE rule_id = 'R08')
UNION ALL
SELECT 'E8 August dip is seasonal (not raised)',
       (SELECT naive_mom_alerts >= 70 AND yoy_alerts <= 3 FROM pub_alerts_by_month WHERE month = 8),
       (SELECT naive_mom_alerts || ' naive alerts, ' || yoy_alerts || ' year-on-year alerts' FROM pub_alerts_by_month WHERE month = 8)
UNION ALL
SELECT 'optimised query: same result, faster',
       (SELECT BOOL_AND(same_result) FROM opt_benchmark)
   AND (SELECT MAX(median_s) FILTER (WHERE query = 'optimized') < MAX(median_s) FILTER (WHERE query = 'slow') FROM opt_benchmark),
       (SELECT string_agg(query || ' ' || round(median_s, 2) || 's', ', ') FROM opt_benchmark);
