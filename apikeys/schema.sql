-- Applied to the production key database on December 9, 2026.
--
-- API keys for the read-only Buffett Legacy Open KG gateway. Modelled on the Alexandria Open KG key
-- table, with one change: the table stores a sha256 hash of each key, never the key itself.

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;

CREATE TABLE IF NOT EXISTS public.buffett_kg_api_keys (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  name text,
  intended_use text,
  key_hash text NOT NULL UNIQUE CHECK (key_hash ~ '^[0-9a-f]{64}$'),
  key_prefix text NOT NULL,
  status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('pending', 'active', 'denied', 'revoked')),
  last_used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS buffett_kg_api_keys_one_open_key_per_email_idx
  ON public.buffett_kg_api_keys (lower(email))
  WHERE status IN ('pending', 'active');

ALTER TABLE public.buffett_kg_api_keys ENABLE ROW LEVEL SECURITY;

-- No policy: only the service role (which bypasses RLS) reads or writes the table.
REVOKE ALL ON public.buffett_kg_api_keys FROM anon, authenticated;

COMMENT ON TABLE public.buffett_kg_api_keys IS
  'Buffett Legacy: keys for the read-only Open KG MCP gateway. Holds key hashes only.';

-- Keeps the key out of PostgREST query strings, and updates last_used_at without a usage log.
CREATE OR REPLACE FUNCTION public.validate_buffett_kg_api_key(p_api_key text)
RETURNS TABLE(key_id uuid)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions
AS $$
BEGIN
  RETURN QUERY
  UPDATE public.buffett_kg_api_keys AS keys
     SET last_used_at = now()
   WHERE keys.key_hash = encode(extensions.digest(p_api_key, 'sha256'), 'hex')
     AND keys.status = 'active'
  RETURNING keys.id;
END;
$$;

REVOKE ALL ON FUNCTION public.validate_buffett_kg_api_key(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.validate_buffett_kg_api_key(text) TO service_role;

-- Self-serve keys. A signed-in reader with a confirmed email gets a key at once. The key is shown
-- once and only its sha256 hash is stored. One key per reader at a time: a new key revokes the old.
-- A support block (status 'denied' on the reader's email) stops new keys.

ALTER TABLE public.buffett_kg_api_keys
  ADD COLUMN IF NOT EXISTS owner_id uuid REFERENCES auth.users(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS buffett_kg_api_keys_owner_idx
  ON public.buffett_kg_api_keys (owner_id)
  WHERE owner_id IS NOT NULL;

-- The reader's current key, without the key itself.
CREATE OR REPLACE FUNCTION public.buffett_kg_my_key()
RETURNS TABLE(status text, key_prefix text, created_at timestamptz, last_used_at timestamptz)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
  SELECT k.status, k.key_prefix, k.created_at, k.last_used_at
    FROM public.buffett_kg_api_keys AS k
   WHERE k.owner_id = auth.uid()
     AND k.status = 'active'
   ORDER BY k.created_at DESC
   LIMIT 1;
$$;

-- Creates a key for the signed-in reader and returns it once. Any earlier key stops working.
CREATE OR REPLACE FUNCTION public.buffett_kg_create_key()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
  v_uid uuid := auth.uid();
  v_email text;
  v_confirmed timestamptz;
  v_key text;
BEGIN
  IF v_uid IS NULL THEN
    RAISE EXCEPTION 'Sign in to create a key.' USING ERRCODE = '28000';
  END IF;

  SELECT u.email, u.email_confirmed_at INTO v_email, v_confirmed
    FROM auth.users AS u
   WHERE u.id = v_uid;

  IF v_email IS NULL OR v_confirmed IS NULL THEN
    RAISE EXCEPTION 'Confirm your email address to create a key.' USING ERRCODE = '28000';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.buffett_kg_api_keys AS k
     WHERE lower(k.email) = lower(v_email) AND k.status = 'denied'
  ) THEN
    RAISE EXCEPTION 'Keys are turned off for this account. Write to hello@lightningstudios.ai.' USING ERRCODE = '42501';
  END IF;

  -- One open key per reader (and per email): the new key replaces the old one.
  UPDATE public.buffett_kg_api_keys AS k
     SET status = 'revoked'
   WHERE (k.owner_id = v_uid OR lower(k.email) = lower(v_email))
     AND k.status IN ('pending', 'active');

  v_key := 'bk_' || translate(encode(extensions.gen_random_bytes(30), 'base64'), '+/=', '-_');

  INSERT INTO public.buffett_kg_api_keys (email, owner_id, key_hash, key_prefix, status, intended_use)
  VALUES (v_email, v_uid, encode(extensions.digest(v_key, 'sha256'), 'hex'), left(v_key, 7), 'active', 'self-serve');

  RETURN v_key;
END;
$$;

-- Turns off the reader's key.
CREATE OR REPLACE FUNCTION public.buffett_kg_revoke_my_key()
RETURNS void
LANGUAGE sql
VOLATILE
SECURITY DEFINER
SET search_path = ''
AS $$
  UPDATE public.buffett_kg_api_keys AS k
     SET status = 'revoked'
   WHERE k.owner_id = auth.uid()
     AND k.status IN ('pending', 'active');
$$;

REVOKE ALL ON FUNCTION public.buffett_kg_my_key() FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.buffett_kg_create_key() FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.buffett_kg_revoke_my_key() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.buffett_kg_my_key() TO authenticated;
GRANT EXECUTE ON FUNCTION public.buffett_kg_create_key() TO authenticated;
GRANT EXECUTE ON FUNCTION public.buffett_kg_revoke_my_key() TO authenticated;
