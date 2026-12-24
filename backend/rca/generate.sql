-- Called within one transaction, with Asia/Kolkata session time and a seeded RNG.
-- 300*50 + 300*(4*7 + 7*6) = 36,000. Each non-peak 11s cycle has 4 sevens.
CREATE TEMP TABLE samples ON COMMIT DROP AS
WITH seconds AS (
 SELECT sec, CASE WHEN sec%3600 BETWEEN 1800 AND 2099 THEN 50
   WHEN (sec%3600 - CASE WHEN sec%3600>=2100 THEN 300 ELSE 0 END)%11<4 THEN 7
   ELSE 6 END AS tps FROM generate_series(0,86399) sec
)
SELECT (d-day_epoch)::bigint*10000000 + sec*100 + slot AS id,
 d::timestamptz + (sec + slot::float8/tps)*interval '1 second' AS ts,
 sec/3600 AS hr, sec%3600/60 AS minute_no,
 (1+floor(random()*16))::int AS merchant,
 (ARRAY[1,2,2,3,3,4,4,4,4,4])[1+floor(random()*10)::int] AS method,
 CASE WHEN random()<0.8 THEN 1 ELSE 2 END AS priority,
 (1+floor(random()*6))::int AS bank,
 (1+floor(random()*4))::int AS app,
 (1+floor(random()*4))::int AS network,
 (ARRAY['north','east','west','south'])[1+floor(random()*4)::int] AS region,
 (ARRAY['android','ios','web'])[1+floor(random()*3)::int] AS os,
 (ARRAY['3.1','3.2','3.3'])[1+floor(random()*3)::int] AS version,
 (1+floor(random()*60000))::int AS customer,
 (10000+floor(random()^3*3000000))::bigint AS amount,
 (65+floor(random()*360))::int AS base_ms, random() AS noise, random() AS lottery
FROM seconds CROSS JOIN LATERAL generate_series(0,tps-1) slot
CROSS JOIN (SELECT business_date AS d, date '2000-01-01' AS day_epoch FROM run_day) dates;

-- Build only eligible method/merchant/gateway combinations. Do not persist test labels.
CREATE TEMP TABLE workload ON COMMIT DROP AS
WITH scoped AS (
 SELECT x.*,r.id AS route,r.gateway_id,a.handle,s.id AS slab,
   (amount*s.rate_bps+5000)/10000+s.flat_paise AS price,
   i.service,i.error,i.extra_ms,i.log,i.pct,
   (minute_no>=i.start_min AND minute_no<i.stop_min AND
    pg_temp.matches_scope(i.dimension,i.target,merchant,method,r.gateway_id,bank,
         CASE WHEN method=4 THEN app END,CASE WHEN method IN (2,3) THEN network END,
         region,os,version)) AS eligible
 FROM samples x JOIN incidents i USING(hr)
 JOIN merchant_routes r ON r.merchant_id=x.merchant AND r.method_id=x.method AND r.priority=x.priority
 JOIN merchant_gateways mg ON mg.merchant_id=r.merchant_id AND mg.gateway_id=r.gateway_id AND mg.enabled
 JOIN merchant_config cfg ON cfg.merchant_id=x.merchant AND cfg.active AND x.amount<=cfg.max_payment_paise
 JOIN charge_slabs s ON s.plan_id=cfg.plan_id AND s.method_id=x.method
    AND amount>=s.min_paise AND amount<s.end_paise
 JOIN tpap_apps a ON a.id=x.app
), ranked AS (
 SELECT *,eligible AND row_number() OVER w <= round(count(*) OVER
   (PARTITION BY hr,eligible)*pct/100.0) AS injected
 FROM scoped WINDOW w AS (PARTITION BY hr,eligible ORDER BY lottery,id)
), labeled AS (
 SELECT *, CASE WHEN injected AND error<>'SLOW' THEN error
   WHEN NOT injected AND (NOT eligible OR error='SLOW') AND noise<0.02 THEN 'DECLINED' END AS code,
   base_ms+CASE WHEN injected THEN extra_ms ELSE 0 END AS elapsed_ms
 FROM ranked
)
SELECT *,CASE WHEN code IS NULL THEN 'SUCCESS' WHEN code='WAITING' THEN 'PENDING' ELSE 'FAILED' END AS outcome,
 CASE WHEN injected THEN service WHEN code IS NOT NULL THEN 3 ELSE 1 END AS source
FROM labeled ORDER BY id;

INSERT INTO transactions
SELECT id,ts,CASE WHEN outcome<>'PENDING' THEN ts+elapsed_ms*interval '1 millisecond' END,
 amount,CASE WHEN outcome='SUCCESS' THEN price ELSE 0 END,
 CASE WHEN outcome='SUCCESS' THEN (price*18+50)/100 ELSE 0 END,
 route,slab,bank,CASE WHEN method=4 THEN app END,CASE WHEN method IN (2,3) THEN network END,
 CASE WHEN method=4 THEN 'demo'||customer||'@'||handle END,
 CASE WHEN method IN (2,3) THEN (ARRAY['Classic','Gold','Platinum'])[1+customer%3] END,
 CASE WHEN method IN (2,3) THEN lpad((customer%10000)::text,4,'0') END,
 customer,region,os,version,outcome,code,elapsed_ms,md5('trace/'||id)::uuid,
 'ORD-'||id,'GW-'||gateway_id||'-'||id,CASE WHEN outcome='SUCCESS' THEN lpad(id::text,12,'0') END,
 (ARRAY['redirect','3DS','3DS','intent'])[method],CASE WHEN os='web' THEN 'browser' ELSE 'mobile' END
FROM workload;

INSERT INTO transaction_events SELECT id,ts,'CREATED' FROM workload
UNION ALL SELECT id,ts+elapsed_ms*interval '1 millisecond',outcome FROM workload;

INSERT INTO refunds
 SELECT id,ts+interval '10 minutes',CASE WHEN customer%2=0 THEN amount ELSE amount/2 END,
 CASE WHEN noise<0.035 THEN 'PENDING' ELSE 'SUCCESS' END
 FROM workload WHERE outcome='SUCCESS' AND noise>=0.02 AND noise<0.05;
INSERT INTO settlement_batches
 SELECT merchant,business_date,business_date+c.settlement_days,sum(amount),sum(price),
 sum((price*18+50)/100),sum(amount-price-(price*18+50)/100)
 FROM workload JOIN merchant_config c ON c.merchant_id=merchant CROSS JOIN run_day
 WHERE outcome='SUCCESS' GROUP BY merchant,business_date,c.settlement_days;

-- Store every abnormal trace and a deterministic sample of normal requests.
INSERT INTO elk_logs
 SELECT id,ts+elapsed_ms*interval '1 millisecond',source,
 CASE WHEN outcome='FAILED' THEN 'ERROR' WHEN injected THEN 'WARN' ELSE 'INFO' END,
 'svc-'||source||'-pod-'||(1+customer%4),
 CASE WHEN injected THEN log WHEN code='DECLINED' THEN 'issuer declined: insufficient funds'
 ELSE 'authorization completed' END FROM workload WHERE injected OR code IS NOT NULL OR customer%100=0;
INSERT INTO apm_spans
 SELECT id,source,ts,elapsed_ms,
 CASE WHEN code='THROTTLED' THEN 429 WHEN code='TIMEOUT' THEN 504 WHEN code='UNAVAILABLE' THEN 503
 WHEN code='WAITING' THEN 202 WHEN code IS NULL THEN 200 ELSE 422 END,
 CASE WHEN source IN (2,3,4,5,11,12) THEN elapsed_ms-30 ELSE 10 END,
 CASE WHEN source=6 THEN elapsed_ms-30 ELSE 8 END
 FROM workload WHERE injected OR code IS NOT NULL OR customer%100=0;
INSERT INTO api_metrics
 SELECT date_trunc('minute',ts),method,gateway_id,bank,count(*),
 count(*) FILTER (WHERE outcome='FAILED'),count(*) FILTER (WHERE outcome='PENDING'),
 percentile_disc(0.50) WITHIN GROUP (ORDER BY elapsed_ms),
 percentile_disc(0.95) WITHIN GROUP (ORDER BY elapsed_ms),
 percentile_disc(0.99) WITHIN GROUP (ORDER BY elapsed_ms)
 FROM workload GROUP BY 1,2,3,4;
INSERT INTO system_health
 WITH checks AS (
 SELECT business_date::timestamptz+minute_idx*interval '1 minute' AS ts,
 sv.id AS service_id,minute_idx, metric,reading
 FROM run_day CROSS JOIN generate_series(0,1439) minute_idx CROSS JOIN services sv
 LEFT JOIN incidents i ON i.hr=minute_idx/60 AND i.service=sv.id
   AND minute_idx%60>=i.start_min AND minute_idx%60<i.stop_min
 )
 SELECT ts,service_id,CASE WHEN metric IS NULL THEN 'HEALTHY' ELSE 'DEGRADED' END,
 CASE WHEN metric='cpu_pct' THEN reading ELSE 25+minute_idx%17 END,
 CASE WHEN metric='memory_pct' THEN reading ELSE 45+minute_idx%14 END,
 CASE WHEN metric='pool_pct' THEN reading ELSE 30+minute_idx%11 END,
 CASE WHEN metric='queue_depth' THEN reading ELSE minute_idx%35 END,
 CASE WHEN metric='upstream_p95_ms' THEN reading ELSE 10+minute_idx%29 END,metric,reading
 FROM checks;
