-- REQ-033. Install once inside payment_rca only. All monetary columns use paise.
CREATE TABLE playground_version (version integer PRIMARY KEY CHECK (version=1));
INSERT INTO playground_version VALUES (1);
CREATE TABLE merchant_details (
 id smallint PRIMARY KEY, merchant_code text UNIQUE NOT NULL, display_name text NOT NULL,
 city text NOT NULL, business_category text NOT NULL, support_email text UNIQUE NOT NULL,
 rating numeric(2,1) CHECK (rating BETWEEN 0 AND 5), kyc_status text NOT NULL,
 onboarded_on date NOT NULL
);
CREATE TABLE banks (id smallint PRIMARY KEY, name text UNIQUE NOT NULL, bank_code text UNIQUE NOT NULL);
CREATE TABLE tpap_apps (id smallint PRIMARY KEY, name text UNIQUE NOT NULL, handle text UNIQUE NOT NULL);
CREATE TABLE card_networks (id smallint PRIMARY KEY, name text UNIQUE NOT NULL);
CREATE TABLE payment_methods (id smallint PRIMARY KEY, name text UNIQUE NOT NULL, endpoint text NOT NULL);
CREATE TABLE gateways (id smallint PRIMARY KEY, name text UNIQUE NOT NULL, host text UNIQUE NOT NULL);
CREATE TABLE pricing_plans (id smallint PRIMARY KEY, name text UNIQUE NOT NULL);
CREATE TABLE merchant_config (
 merchant_id smallint PRIMARY KEY REFERENCES merchant_details, plan_id smallint NOT NULL REFERENCES pricing_plans,
 active boolean NOT NULL, settlement_days smallint NOT NULL CHECK (settlement_days >= 0),
 webhook_url text NOT NULL, timeout_ms integer NOT NULL, max_retries smallint NOT NULL,
 fraud_check boolean NOT NULL, currency char(3) NOT NULL DEFAULT 'INR',
 max_payment_paise bigint NOT NULL CHECK (max_payment_paise BETWEEN 1 AND 10000000000)
);
CREATE TABLE gateway_methods (
 gateway_id smallint REFERENCES gateways, method_id smallint REFERENCES payment_methods,
 PRIMARY KEY(gateway_id,method_id)
);
CREATE TABLE merchant_gateways (
 merchant_id smallint REFERENCES merchant_details, gateway_id smallint REFERENCES gateways,
 enabled boolean NOT NULL, PRIMARY KEY(merchant_id,gateway_id)
);
CREATE TABLE merchant_routes (
 id smallint PRIMARY KEY, merchant_id smallint NOT NULL, method_id smallint NOT NULL,
 gateway_id smallint NOT NULL, priority smallint NOT NULL CHECK (priority>0),
 UNIQUE(merchant_id,method_id,priority), UNIQUE(merchant_id,method_id,gateway_id),
 FOREIGN KEY(merchant_id,gateway_id) REFERENCES merchant_gateways,
 FOREIGN KEY(gateway_id,method_id) REFERENCES gateway_methods
);
-- Lower bound inclusive, upper exclusive. 10 crore rupees = 10 billion paise.
CREATE TABLE charge_slabs (
 id smallint PRIMARY KEY, plan_id smallint NOT NULL REFERENCES pricing_plans,
 method_id smallint NOT NULL REFERENCES payment_methods,
 min_paise bigint NOT NULL, end_paise bigint NOT NULL,
 rate_bps integer NOT NULL CHECK(rate_bps BETWEEN 0 AND 10000),
 flat_paise integer NOT NULL CHECK(flat_paise>=0),
 CHECK (min_paise>=0 AND min_paise<end_paise AND end_paise<=10000000001),
 EXCLUDE USING gist (int4range(plan_id::integer,plan_id::integer,'[]') WITH &&,
                     int4range(method_id::integer,method_id::integer,'[]') WITH &&,
                     int8range(min_paise,end_paise) WITH &&)
);
CREATE VIEW netbanking_charges AS SELECT * FROM charge_slabs WHERE method_id=1;
CREATE VIEW credit_card_charges AS SELECT * FROM charge_slabs WHERE method_id=2;
CREATE VIEW debit_card_charges AS SELECT * FROM charge_slabs WHERE method_id=3;
CREATE VIEW upi_charges AS SELECT * FROM charge_slabs WHERE method_id=4;
CREATE TABLE services (id smallint PRIMARY KEY, name text UNIQUE NOT NULL, dependency text NOT NULL);
CREATE TABLE error_codes (code text PRIMARY KEY, category text NOT NULL, retryable boolean NOT NULL);
CREATE TABLE simulation_days (business_date date PRIMARY KEY, seed integer NOT NULL, generated_at timestamptz DEFAULT now());
CREATE TABLE transactions (
 id bigint PRIMARY KEY, created_at timestamptz NOT NULL, completed_at timestamptz,
 amount_paise bigint NOT NULL CHECK(amount_paise BETWEEN 1 AND 10000000000),
 fee_paise bigint NOT NULL CHECK(fee_paise>=0), tax_paise bigint NOT NULL CHECK(tax_paise>=0),
 route_id smallint NOT NULL REFERENCES merchant_routes, slab_id smallint NOT NULL REFERENCES charge_slabs,
 issuer_bank_id smallint NOT NULL REFERENCES banks, tpap_id smallint REFERENCES tpap_apps,
 network_id smallint REFERENCES card_networks, vpa text, card_name text, card_last4 char(4),
 customer_id integer NOT NULL, region text NOT NULL, device_os text NOT NULL, app_version text NOT NULL,
 status text NOT NULL CHECK(status IN ('SUCCESS','FAILED','PENDING')),
 error_code text REFERENCES error_codes, latency_ms integer NOT NULL CHECK(latency_ms>0),
 trace_id uuid NOT NULL UNIQUE, order_id text UNIQUE NOT NULL, gateway_ref text UNIQUE NOT NULL,
 rrn text, auth_mode text NOT NULL, channel text NOT NULL,
 CHECK ((status='SUCCESS')=(error_code IS NULL)),
 CHECK ((status='PENDING')=(completed_at IS NULL)),
 CHECK ((tpap_id IS NULL)=(vpa IS NULL)),
 CHECK ((network_id IS NULL)=(card_last4 IS NULL)),
 CHECK (network_id IS NULL OR tpap_id IS NULL)
);
CREATE INDEX tx_time ON transactions(created_at);
CREATE INDEX tx_route ON transactions(route_id,created_at);
CREATE INDEX tx_failures ON transactions(error_code,created_at) WHERE error_code IS NOT NULL;
CREATE INDEX tx_bank ON transactions(issuer_bank_id,created_at);
CREATE INDEX tx_tpap ON transactions(tpap_id,created_at) WHERE tpap_id IS NOT NULL;
CREATE INDEX tx_network ON transactions(network_id,created_at) WHERE network_id IS NOT NULL;
CREATE TABLE transaction_events (
 transaction_id bigint REFERENCES transactions, occurred_at timestamptz NOT NULL,
 state text NOT NULL, PRIMARY KEY(transaction_id,state)
);
CREATE TABLE refunds (
 transaction_id bigint REFERENCES transactions PRIMARY KEY, requested_at timestamptz NOT NULL,
 amount_paise bigint NOT NULL CHECK(amount_paise>0), status text NOT NULL
);
CREATE TABLE settlement_batches (
 merchant_id smallint REFERENCES merchant_details, business_date date REFERENCES simulation_days,
 due_date date NOT NULL, gross_paise bigint NOT NULL, fees_paise bigint NOT NULL,
 tax_paise bigint NOT NULL, net_paise bigint NOT NULL, PRIMARY KEY(merchant_id,business_date)
);
CREATE TABLE elk_logs (
 transaction_id bigint REFERENCES transactions PRIMARY KEY, logged_at timestamptz NOT NULL,
 service_id smallint NOT NULL REFERENCES services, severity text NOT NULL,
 pod text NOT NULL, message text NOT NULL
);
CREATE INDEX elk_time ON elk_logs(service_id,logged_at);
CREATE TABLE apm_spans (
 transaction_id bigint REFERENCES transactions PRIMARY KEY, service_id smallint NOT NULL REFERENCES services,
 started_at timestamptz NOT NULL, duration_ms integer NOT NULL, http_status integer NOT NULL,
 dependency_ms integer NOT NULL, db_ms integer NOT NULL
);
CREATE INDEX span_time ON apm_spans(service_id,started_at);
CREATE TABLE api_metrics (
 bucket timestamptz, method_id smallint REFERENCES payment_methods,
 gateway_id smallint REFERENCES gateways, issuer_bank_id smallint REFERENCES banks,
 requests integer NOT NULL, failed integer NOT NULL, pending integer NOT NULL,
 p50_ms integer NOT NULL, p95_ms integer NOT NULL, p99_ms integer NOT NULL,
 PRIMARY KEY(bucket,method_id,gateway_id,issuer_bank_id)
);
CREATE TABLE system_health (
 bucket timestamptz, service_id smallint REFERENCES services,
 health text NOT NULL, cpu_pct integer NOT NULL, memory_pct integer NOT NULL,
 pool_pct integer NOT NULL, queue_depth integer NOT NULL, probe_ms integer NOT NULL,
 metric text, metric_value integer, PRIMARY KEY(bucket,service_id)
);
CREATE VIEW payment_details AS
 SELECT t.*, r.merchant_id,m.merchant_code,m.display_name AS merchant_name,
 m.business_category,r.gateway_id,g.name AS gateway,r.method_id,p.name AS payment_method,
 p.endpoint,b.name AS issuer_bank,a.name AS tpap_app,n.name AS card_network,
 c.currency,s.rate_bps,s.flat_paise,t.amount_paise/100.0 AS amount_inr,
 t.created_at AT TIME ZONE 'Asia/Kolkata' AS created_ist
 FROM transactions t JOIN merchant_routes r ON r.id=t.route_id
 JOIN merchant_details m ON m.id=r.merchant_id JOIN merchant_config c ON c.merchant_id=m.id
 JOIN gateways g ON g.id=r.gateway_id JOIN payment_methods p ON p.id=r.method_id
 JOIN banks b ON b.id=t.issuer_bank_id JOIN charge_slabs s ON s.id=t.slab_id
 LEFT JOIN tpap_apps a ON a.id=t.tpap_id LEFT JOIN card_networks n ON n.id=t.network_id;
CREATE VIEW trace_details AS
 SELECT t.trace_id,t.id,t.created_at,t.status,t.error_code,t.latency_ms,
 l.severity,l.pod,l.message,s.name AS service,s.dependency,
 a.http_status,a.duration_ms,a.dependency_ms,a.db_ms
 FROM transactions t JOIN apm_spans a ON a.transaction_id=t.id
 JOIN services s ON a.service_id=s.id LEFT JOIN elk_logs l ON l.transaction_id=t.id;
