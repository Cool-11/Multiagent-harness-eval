BEGIN;

CREATE TABLE IF NOT EXISTS experiments (
  id uuid PRIMARY KEY,
  request_key text NOT NULL UNIQUE,
  plan_digest text NOT NULL,
  plan jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','running','completed','partial','needs_review')),
  summary jsonb
);

CREATE TABLE IF NOT EXISTS experiment_slots (
  experiment_id uuid REFERENCES experiments(id),
  ordinal integer CHECK (ordinal > 0),
  case_name text NOT NULL,
  state text NOT NULL DEFAULT 'queued',
  score smallint CHECK (score IN (0,1)),
  reason text,
  spent_micro_cny bigint CHECK (spent_micro_cny >= 0),
  PRIMARY KEY (experiment_id, ordinal),
  CHECK ((state = 'scored') = (score IS NOT NULL))
);

COMMIT;
