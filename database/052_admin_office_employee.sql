-- An administrative personnel classification, not a restaurant or a platform scope.
ALTER TABLE users ADD COLUMN IF NOT EXISTS office_employee boolean NOT NULL DEFAULT FALSE;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'users'::regclass
          AND conname = 'users_office_employee_no_restaurant'
    ) THEN
        ALTER TABLE users ADD CONSTRAINT users_office_employee_no_restaurant
            CHECK (NOT office_employee OR COALESCE(restaurant_key, '') = '');
    END IF;
END $$;
