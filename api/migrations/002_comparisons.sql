CREATE TABLE IF NOT EXISTS comparisons (
  id uuid PRIMARY KEY,
  request_key text NOT NULL UNIQUE,
  plan jsonb NOT NULL,
  plan_digest text NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN
    ('queued','running','completed','partial','needs_review')),
  report jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
