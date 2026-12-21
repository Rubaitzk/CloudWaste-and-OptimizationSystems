-- 90-day API key rotation and two-step sign-in (TOTP) for users.
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS api_key_created_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT false;
