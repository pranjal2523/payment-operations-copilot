-- Independent, read-only reconciliation for the date in the run_day temp table.
WITH payments AS (
 SELECT t.*, r.method_id, r.merchant_id, r.gateway_id, c.plan_id, c.active,
        s.rate_bps, s.flat_paise, s.plan_id AS applied_plan, s.method_id AS applied_method,
        s.min_paise,s.end_paise,g.enabled,
        CASE WHEN t.status='SUCCESS' THEN (t.amount_paise*s.rate_bps+5000)/10000+s.flat_paise
             ELSE 0 END AS expected_fee
 FROM run_day d JOIN transactions t ON t.created_at>=d.business_date::timestamptz
     AND t.created_at<(d.business_date+1)::timestamptz
 JOIN merchant_routes r ON r.id=t.route_id
 JOIN merchant_config c ON c.merchant_id=r.merchant_id
 JOIN merchant_gateways g ON g.merchant_id=r.merchant_id AND g.gateway_id=r.gateway_id
 JOIN charge_slabs s ON s.id=t.slab_id
)
SELECT count(*) AS payments,
 count(*) FILTER(WHERE NOT active OR NOT enabled OR plan_id<>applied_plan
    OR method_id<>applied_method OR amount_paise<min_paise OR amount_paise>=end_paise
    OR fee_paise<>expected_fee OR tax_paise<>(expected_fee*18+50)/100
    OR (method_id=4)<>(tpap_id IS NOT NULL) OR (method_id IN (2,3))<>(network_id IS NOT NULL)
 ) AS inconsistent,
 count(*) FILTER(WHERE status='SUCCESS') AS successful,
 count(*) FILTER(WHERE status='FAILED') AS failed,
 count(*) FILTER(WHERE status='PENDING') AS pending
FROM payments;
