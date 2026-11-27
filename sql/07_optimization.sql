-- 07 OPTIMISATION (M4). Same result, two queries: BEV share by country, 2025, from the raw vehicle files.
-- src/run_sql.py runs each query 5 times, keeps the median time and stores the EXPLAIN ANALYZE summary
-- in table opt_benchmark. Blocks are separated by "-- @query <name>".

-- @query slow
-- reads every partition and every column (SELECT *), filters on a cast (no partition pruning)
-- and recomputes the BEV count with a correlated subquery per country
WITH v AS (
    SELECT * FROM read_parquet('data/simulated/vehicles/*/*/*.parquet', hive_partitioning = true)
)
SELECT a.country,
       (SELECT COUNT(*) FROM v b
         WHERE b.country = a.country AND CAST(b.year AS VARCHAR) = '2025' AND b.energy_code = 'BEV') / COUNT(*) AS bev_share
FROM v a
WHERE CAST(a.year AS VARCHAR) = '2025'
GROUP BY a.country
ORDER BY a.country;

-- @query optimized
-- partition pruning (filter on the hive key), projection of the two needed columns,
-- one pass with conditional aggregation instead of a correlated subquery
SELECT country,
       COUNT(*) FILTER (WHERE energy_code = 'BEV') / COUNT(*) AS bev_share
FROM read_parquet('data/simulated/vehicles/*/*/*.parquet', hive_partitioning = true)
WHERE year = 2025
GROUP BY country
ORDER BY country;
