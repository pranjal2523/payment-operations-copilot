INSERT INTO merchant_details
SELECT i, 'PP-'||(100+i), name, city, category, 'support'||i||'@merchant.invalid',
 rating,'verified',date '2023-01-01'+i FROM (VALUES
 (1,'Copper Kite Bazaar','Jaipur','Home furnishings',4.8),
 (2,'Mintquay Grocers','Pune','Groceries',4.4),
 (3,'Amber Spool Studio','Surat','Textiles',4.7),
 (4,'Banyan Loop Books','Kochi','Books',4.2),
 (5,'Quill Orbit Learning','Bengaluru','Education',4.9),
 (6,'Lakeglass Music Lab','Chennai','Music',4.6),
 (7,'Blue Finch Campus','Lucknow','Education',4.1),
 (8,'Trellis Byte Press','Hyderabad','Publishing',4.5),
 (9,'Skyloom Transit','Indore','Travel',4.3),
 (10,'Marigold Jetty Stays','Goa','Hotels',4.8),
 (11,'Cloudbell Tickets','Mumbai','Events',4.0),
 (12,'Fernrail Adventures','Delhi','Travel',4.6),
 (13,'Nila Crate Logistics','Nagpur','Logistics',4.7),
 (14,'Driftwood Deskworks','Kolkata','Office supplies',4.4),
 (15,'Saffron Dial Repairs','Ahmedabad','Repairs',4.9),
 (16,'Stonepetal Supply','Chandigarh','Distribution',4.5)
) AS m(i,name,city,category,rating);
INSERT INTO banks VALUES (1,'Coral Bank','COR'),(2,'Summit Bank','SUM'),(3,'Acorn Bank','ACR'),
 (4,'Spruce Bank','SPR'),(5,'Tide Bank','TID'),(6,'Prism Bank','PRI');
INSERT INTO tpap_apps VALUES (1,'LimePay','lime'),(2,'CometPay','comet'),(3,'BlueTap','blue'),(4,'ZipLeaf','zip');
INSERT INTO card_networks VALUES (1,'Visa'),(2,'Mastercard'),(3,'RuPay'),(4,'Amex');
INSERT INTO payment_methods VALUES (1,'netbanking','/netbanking/redirect'),(2,'credit_card','/cards/credit'),
 (3,'debit_card','/cards/debit'),(4,'upi','/upi/intent');
INSERT INTO gateways VALUES (1,'North','north.invalid'),(2,'East','east.invalid'),
 (3,'West','west.invalid'),(4,'South','south.invalid');
INSERT INTO pricing_plans VALUES (1,'Standard'),(2,'Flat starter');
INSERT INTO merchant_config
 SELECT id,1+(id%2),true,1+id%3,'https://merchant'||id||'.invalid/callback',5000,2,true,'INR',10000000000
 FROM merchant_details;
INSERT INTO gateway_methods SELECT g.id,p.id FROM gateways g CROSS JOIN payment_methods p;
INSERT INTO merchant_gateways
 SELECT m.id, 1+(m.id+k-2)%4,true FROM merchant_details m CROSS JOIN generate_series(1,2) k;
INSERT INTO merchant_routes
 SELECT ((m.id-1)*4+p.id-1)*2+k,m.id,p.id,1+(m.id+k-2)%4,k
 FROM merchant_details m CROSS JOIN payment_methods p CROSS JOIN generate_series(1,2) k;
INSERT INTO charge_slabs
 SELECT (b.id-1)*12+(p.id-1)*3+t.tier,b.id,p.id,t.lo,t.hi,
 CASE WHEN b.id=2 AND t.tier=1 THEN 0 ELSE t.rate END,
 CASE WHEN b.id=2 AND t.tier=1 THEN 100 ELSE t.flat END
 FROM pricing_plans b CROSS JOIN payment_methods p CROSS JOIN
 (VALUES (1,0,100000,500,0),(2,100000,1000000,200,0),(3,1000000,10000000001,100,500)) t(tier,lo,hi,rate,flat);
INSERT INTO services VALUES
 (1,'payment-api','ingress'),(2,'upi-switch','TPAP'),(3,'bank-adapter','issuer'),
 (4,'card-auth','3DS'),(5,'router','gateway'),(6,'ledger','PostgreSQL'),
 (7,'risk','fraud rules'),(8,'callback','Kafka'),(9,'session','Redis'),
 (10,'checkout','client SDK'),(11,'network','DNS/TLS'),(12,'netbanking','bank redirect');
INSERT INTO error_codes VALUES
 ('DECLINED','business',false),('TIMEOUT','technical',true),('UNAVAILABLE','technical',true),
 ('AUTH_FAILED','authentication',false),('LIMIT','policy',false),('INVALID','validation',false),
 ('WAITING','unconfirmed',false),('THROTTLED','capacity',true);
