CREATE TEMP TABLE run_day (business_date date PRIMARY KEY) ON COMMIT DROP;
CREATE TEMP TABLE incidents (
 hr integer PRIMARY KEY CHECK(hr BETWEEN 0 AND 23),
 start_min integer NOT NULL, stop_min integer NOT NULL, dimension text NOT NULL, target text NOT NULL,
 pct integer NOT NULL CHECK(pct BETWEEN 1 AND 100), service integer NOT NULL, error text NOT NULL,
 extra_ms integer NOT NULL, metric text NOT NULL, reading integer NOT NULL, log text NOT NULL,
 CHECK (start_min>=0 AND start_min<stop_min AND stop_min<=60)
) ON COMMIT DROP;
CREATE FUNCTION pg_temp.matches_scope(dim text, target text, merchant integer, method integer,
 gateway integer, bank integer, app integer, network integer, region text, os text, version text)
RETURNS boolean LANGUAGE SQL IMMUTABLE AS $$
 SELECT coalesce(CASE dim
 WHEN 'all' THEN '*' WHEN 'merchant' THEN merchant::text WHEN 'method' THEN method::text
 WHEN 'gateway' THEN gateway::text WHEN 'bank' THEN bank::text WHEN 'tpap' THEN app::text
 WHEN 'network' THEN network::text WHEN 'region' THEN region WHEN 'os' THEN os
 WHEN 'version' THEN version END = target,false)
$$;
