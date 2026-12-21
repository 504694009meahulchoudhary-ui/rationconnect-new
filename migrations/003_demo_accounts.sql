-- Seed the six fictional demo roles used by the Ration Connect preview.
-- Fixed UUIDs and ON CONFLICT make this safe to apply once or rerun.
-- Passwords are stored only as Argon2id hashes, with no plaintext stored here.

INSERT INTO users (id, email, name, password_hash, role, active)
VALUES
    ('10000000-0000-4000-8000-000000000001', 'beneficiary@rationconnect.local', 'Demo Household', '$argon2id$v=19$m=65536,t=3,p=4$tVKpgeoKQWuIeAR5eyQLuQ$j4j4/iPxIq18mBxkzeQfARC1WKbjgoukK/+6853OceY', 'beneficiary', TRUE),
    ('10000000-0000-4000-8000-000000000002', 'dealer@rationconnect.local', 'Demo Dealer', '$argon2id$v=19$m=65536,t=3,p=4$XqP2VPp0LLODoggXpMv7SA$BT+7S7ut0f/uRtikCDqFv/l+V73DnuXQAQbUODyTd64', 'dealer', TRUE),
    ('10000000-0000-4000-8000-000000000003', 'warehouse@rationconnect.local', 'Demo Warehouse', '$argon2id$v=19$m=65536,t=3,p=4$E6tl2We4oApBYRYtOy3RwA$DgalIsjIAzJEDBRyikowAjoOnj+mPfvuyhedaFWlbsk', 'warehouse', TRUE),
    ('10000000-0000-4000-8000-000000000004', 'transporter@rationconnect.local', 'Demo Transporter', '$argon2id$v=19$m=65536,t=3,p=4$ocMNrAcUlr/lNM08HbebwQ$CEdPl5dPPv2GyczUDrXEL30xP04Mxmx+tgKv1zMl+8M', 'transporter', TRUE),
    ('10000000-0000-4000-8000-000000000005', 'admin@rationconnect.local', 'Demo Administrator', '$argon2id$v=19$m=65536,t=3,p=4$Bqe0rAm9PuBCjSU6ZCfBdw$wZQvP8aaL2NlNDe+eK4SFicPPRVVbo26h5R/qz+wJTU', 'admin', TRUE),
    ('10000000-0000-4000-8000-000000000006', 'grievance@rationconnect.local', 'Demo Grievance Officer', '$argon2id$v=19$m=65536,t=3,p=4$3EA3XGCP+r+Lj/dKxskVoA$4jkcgt9slw56pzRzSQsaRHikSTp5g8QJj4cTnMVKgM4', 'grievance', TRUE)
ON CONFLICT (email) DO NOTHING;
