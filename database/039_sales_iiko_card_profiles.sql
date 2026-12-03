-- Only a fully reconciled card may supply an automatic iiko mapping.
ALTER TABLE sales_iiko_verified ADD COLUMN IF NOT EXISTS card_mapping JSONB;
