-- Count the observable symptoms again from persisted rows, without using workload.
WITH scoped AS (
 SELECT i.hr,i.service,i.error,i.log,t.id,t.status,t.latency_ms,t.error_code,t.created_at
 FROM incidents i CROSS JOIN run_day d JOIN transactions t
   ON t.created_at>=d.business_date::timestamptz AND t.created_at<(d.business_date+1)::timestamptz
 JOIN merchant_routes r ON r.id=t.route_id
 WHERE extract(hour FROM t.created_at)=i.hr
   AND extract(minute FROM t.created_at)>=i.start_min AND extract(minute FROM t.created_at)<i.stop_min
   AND pg_temp.matches_scope(i.dimension,i.target,r.merchant_id,r.method_id,r.gateway_id,
      t.issuer_bank_id,t.tpap_id,t.network_id,t.region,t.device_os,t.app_version)
), counted AS (
 SELECT *, CASE WHEN error='SLOW' THEN latency_ms>2000 ELSE coalesce(error_code=error,false) END AS affected
 FROM scoped
)
SELECT c.hr,s.name AS service,count(*) AS population,count(*) FILTER (WHERE affected) AS affected,
 count(*) FILTER (WHERE c.status='FAILED') AS failed,count(*) FILTER (WHERE c.status='PENDING') AS pending,
 percentile_disc(0.95) WITHIN GROUP (ORDER BY c.latency_ms) AS p95_ms,
 min(c.id) FILTER (WHERE affected) AS sample_id,
 count(*) FILTER (WHERE affected AND l.service_id=c.service AND l.message=c.log
  AND a.service_id=c.service AND a.duration_ms=c.latency_ms AND h.health='DEGRADED') AS verified
FROM counted c JOIN services s ON s.id=c.service
LEFT JOIN elk_logs l ON l.transaction_id=c.id LEFT JOIN apm_spans a ON a.transaction_id=c.id
LEFT JOIN system_health h ON h.bucket=date_trunc('minute',c.created_at) AND h.service_id=c.service
GROUP BY c.hr,s.name ORDER BY c.hr;
