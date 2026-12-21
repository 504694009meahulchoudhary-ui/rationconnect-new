ALTER TABLE transactions
    ADD COLUMN IF NOT EXISTS beneficiary_user_id UUID
    REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_transactions_beneficiary
    ON transactions(beneficiary_user_id, commodity, created);

ALTER TABLE grievances
    ADD COLUMN IF NOT EXISTS user_id UUID
    REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_grievances_user
    ON grievances(user_id, created);
