-- Run with psql -d payment_rca -v day=2026-12-22 -f rca/investigate.sql
-- Illustrates health checks and investigation queries without accessing the key.
BEGIN READ ONLY;
SET LOCAL TIME ZONE 'Asia/Kolkata';
SELECT date_trunc('hour',bucket) AS hour, sum(requests) AS transactions,
       sum(failed) AS failed, sum(pending) AS pending,
       round(100.0*sum(failed)/sum(requests),2) AS failed_pct
FROM api_metrics WHERE bucket>=:'day'::date AND bucket<:'day'::date+1
GROUP BY 1 ORDER BY 1;

SELECT tpap_app,count(*) AS attempts,
       count(*) FILTER(WHERE status='FAILED') AS failures,
       round(100.0*count(*) FILTER(WHERE status='FAILED')/count(*),2) AS failed_pct,
       percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM payment_details
WHERE created_at>=:'day'::date+time '01:08' AND created_at<:'day'::date+time '01:26'
  AND payment_method='upi' GROUP BY 1 ORDER BY 4 DESC;

SELECT s.name,min(h.bucket) AS start_at,max(h.bucket)+interval '1 minute' AS end_exclusive,
       h.metric,max(h.metric_value) AS peak
FROM system_health h JOIN services s ON s.id=h.service_id
WHERE h.bucket>=:'day'::date AND h.bucket<:'day'::date+1 AND h.health='DEGRADED'
GROUP BY 1,h.metric ORDER BY 2;

SELECT t.id,t.trace_id,t.tpap_app,t.gateway,t.issuer_bank,t.error_code,
       l.message,a.duration_ms,a.http_status
FROM payment_details t JOIN elk_logs l ON t.id=l.transaction_id
JOIN apm_spans a ON a.transaction_id=t.id
WHERE t.created_at>=:'day'::date+time '01:08' AND t.created_at<:'day'::date+time '01:26'
  AND t.payment_method='upi' AND t.status='FAILED'
ORDER BY t.created_at LIMIT 5;
COMMIT;
