-- Руководитель: KPI карточки за выбранный период.
SELECT
  COALESCE(SUM(fs.revenue), 0) AS revenue,
  COUNT(DISTINCT fs.sale_id) AS checks,
  COALESCE(SUM(fs.revenue) / NULLIF(COUNT(DISTINCT fs.sale_id), 0), 0) AS average_check
FROM analytics.fact_sales fs
JOIN analytics.dim_date d ON d.date_key = fs.date_key
WHERE $__timeFilter(d.full_date);

-- Выручка по торговым точкам.
SELECT o.outlet_name, SUM(fs.revenue) AS revenue
FROM analytics.fact_sales fs
JOIN analytics.dim_outlet o ON o.outlet_key = fs.outlet_key
JOIN analytics.dim_date d ON d.date_key = fs.date_key
WHERE $__timeFilter(d.full_date)
GROUP BY o.outlet_name
ORDER BY revenue DESC;

-- Динамика выручки по дням.
SELECT d.full_date AS time, SUM(fs.revenue) AS revenue
FROM analytics.fact_sales fs
JOIN analytics.dim_date d ON d.date_key = fs.date_key
WHERE $__timeFilter(d.full_date)
GROUP BY d.full_date ORDER BY d.full_date;

-- ИТ-дежурный: последние ETL-запуски.
SELECT started_at AS time, status, finished_at, rows_loaded, error_message
FROM analytics.etl_runs
ORDER BY started_at DESC LIMIT 50;

-- ИТ-дежурный: проверки качества данных.
SELECT checked_at AS time, check_name, status, details
FROM analytics.dq_results
ORDER BY checked_at DESC LIMIT 100;
