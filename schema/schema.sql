-- Economic Intelligence Engine — SQLite schema (portable to D1 / PostgreSQL later)
-- Vintage rule: never UPDATE an observation value. A revision is a new row.
-- observation_date = the period the value refers to.
-- publication_date = the date the source released that vintage, or the pull
-- date when the official publication date is Unknown (noted in quality_flag).

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS variable_master (
  variable_id              TEXT PRIMARY KEY,
  name                     TEXT NOT NULL,
  family                   TEXT NOT NULL,
  definition               TEXT NOT NULL,
  economic_meaning         TEXT,
  unit                     TEXT NOT NULL,
  measurement_frequency    TEXT NOT NULL,
  geographic_applicability TEXT,
  product_or_grade         TEXT,
  data_availability        TEXT NOT NULL,
  data_reliability         TEXT,
  update_frequency         TEXT,
  transformation_method    TEXT,
  historical_coverage      TEXT,
  is_proxy                 INTEGER NOT NULL DEFAULT 0,
  proxy_of_variable_id     TEXT REFERENCES variable_master(variable_id),
  aliases                  TEXT,
  version                  INTEGER NOT NULL DEFAULT 1,
  effective_from           TEXT NOT NULL,
  retired_on               TEXT,
  last_updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS data_sources (
  source_id            TEXT PRIMARY KEY,
  institution          TEXT NOT NULL,
  dataset_name         TEXT NOT NULL,
  homepage_url         TEXT,
  endpoint_url         TEXT,
  access_method        TEXT,
  licence_or_terms     TEXT,
  machine_readable     INTEGER NOT NULL DEFAULT 0,
  notes                TEXT,
  last_successful_pull TEXT,
  last_updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_series_mapping (
  source_series_id            TEXT PRIMARY KEY,
  variable_id                 TEXT NOT NULL REFERENCES variable_master(variable_id),
  source_id                   TEXT NOT NULL REFERENCES data_sources(source_id),
  series_identifier           TEXT,
  series_name                 TEXT NOT NULL,
  unit_native                 TEXT NOT NULL,
  frequency                   TEXT NOT NULL,
  geography                   TEXT,
  product_or_grade            TEXT,
  is_primary                  INTEGER NOT NULL DEFAULT 0,
  is_proxy                    INTEGER NOT NULL DEFAULT 0,
  transformation_to_canonical TEXT,
  ingest_adapter              TEXT,
  ingest_key                  TEXT,
  start_date                  TEXT,
  end_date                    TEXT,
  status                      TEXT NOT NULL,
  last_updated_at             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS observations (
  observation_id   TEXT PRIMARY KEY,
  variable_id      TEXT NOT NULL REFERENCES variable_master(variable_id),
  source_series_id TEXT NOT NULL REFERENCES source_series_mapping(source_series_id),
  observation_date TEXT NOT NULL,
  publication_date TEXT NOT NULL,
  pulled_at        TEXT NOT NULL,
  geography        TEXT NOT NULL,
  product_or_grade TEXT NOT NULL DEFAULT '',
  value            REAL,
  value_text       TEXT,
  unit             TEXT NOT NULL,
  unit_native      TEXT NOT NULL,
  value_native     REAL,
  frequency        TEXT NOT NULL,
  revision_no      INTEGER NOT NULL DEFAULT 1,
  revision_status  TEXT NOT NULL,
  supersedes_id    TEXT REFERENCES observations(observation_id),
  is_missing       INTEGER NOT NULL DEFAULT 0,
  quality_flag     TEXT,
  source_reference TEXT,
  raw_pointer      TEXT,
  last_updated_at  TEXT NOT NULL,
  UNIQUE (source_series_id, observation_date, publication_date, geography, product_or_grade, revision_no)
);
CREATE INDEX IF NOT EXISTS ix_obs_var_date ON observations(variable_id, observation_date, publication_date);
CREATE INDEX IF NOT EXISTS ix_obs_latest ON observations(source_series_id, observation_date, revision_no);

CREATE TABLE IF NOT EXISTS relationship_edges (
  edge_id                 TEXT PRIMARY KEY,
  source_variable_id      TEXT NOT NULL REFERENCES variable_master(variable_id),
  dest_variable_id        TEXT NOT NULL REFERENCES variable_master(variable_id),
  direction               TEXT NOT NULL,
  mechanism               TEXT NOT NULL,
  strength                TEXT NOT NULL,
  sensitivity_coefficient REAL,
  coefficient_method      TEXT,
  time_lag_min_days       INTEGER,
  time_lag_max_days       INTEGER,
  lag_label               TEXT,
  geography               TEXT,
  conditions_json         TEXT,
  classification          TEXT,
  network                 TEXT,
  evidence_class          TEXT NOT NULL,
  confidence              TEXT NOT NULL,
  validation_status       TEXT NOT NULL,
  source_reference        TEXT,
  version                 INTEGER NOT NULL DEFAULT 1,
  effective_from          TEXT NOT NULL,
  retired_on              TEXT,
  last_updated_at         TEXT NOT NULL,
  CHECK (source_variable_id <> dest_variable_id)
);

CREATE TABLE IF NOT EXISTS industry_master (
  industry_id          TEXT PRIMARY KEY,
  name                 TEXT NOT NULL,
  parent_industry_id   TEXT REFERENCES industry_master(industry_id),
  prd_priority_group   TEXT,
  sut_columns_json     TEXT,
  status               TEXT NOT NULL,
  geographic_focus     TEXT,
  version              INTEGER NOT NULL DEFAULT 1,
  last_updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS business_model_master (
  business_model_id TEXT PRIMARY KEY,
  industry_id       TEXT NOT NULL REFERENCES industry_master(industry_id),
  name              TEXT NOT NULL,
  description       TEXT,
  version           INTEGER NOT NULL DEFAULT 1,
  last_updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS industry_sensitivity (
  sensitivity_id         TEXT PRIMARY KEY,
  industry_id            TEXT NOT NULL REFERENCES industry_master(industry_id),
  variable_id            TEXT NOT NULL REFERENCES variable_master(variable_id),
  exposure               TEXT NOT NULL,
  impact_direction       TEXT NOT NULL,
  sensitivity_magnitude  TEXT NOT NULL,
  transmission_mechanism TEXT NOT NULL,
  time_lag_label         TEXT,
  pass_through           TEXT,
  mitigating_factors     TEXT,
  amplifying_factors     TEXT,
  channel                TEXT,
  confidence             TEXT NOT NULL,
  evidence_class         TEXT NOT NULL,
  sut_weight             REAL,
  sut_weight_note        TEXT,
  version                INTEGER NOT NULL DEFAULT 1,
  effective_from         TEXT NOT NULL,
  retired_on             TEXT,
  last_updated_at        TEXT NOT NULL,
  UNIQUE (industry_id, variable_id, channel, version)
);

CREATE TABLE IF NOT EXISTS business_model_sensitivity (
  bm_sensitivity_id      TEXT PRIMARY KEY,
  business_model_id      TEXT NOT NULL REFERENCES business_model_master(business_model_id),
  variable_id            TEXT NOT NULL REFERENCES variable_master(variable_id),
  exposure               TEXT NOT NULL,
  impact_direction       TEXT NOT NULL,
  sensitivity_magnitude  TEXT NOT NULL,
  transmission_mechanism TEXT NOT NULL,
  time_lag_label         TEXT,
  pass_through           TEXT,
  elasticity             REAL,
  elasticity_basis       TEXT,
  confidence             TEXT NOT NULL,
  evidence_class         TEXT NOT NULL,
  version                INTEGER NOT NULL DEFAULT 1,
  effective_from         TEXT NOT NULL,
  retired_on             TEXT,
  last_updated_at        TEXT NOT NULL,
  UNIQUE (business_model_id, variable_id, version)
);

CREATE TABLE IF NOT EXISTS economic_events (
  event_id           TEXT PRIMARY KEY,
  detected_at        TEXT NOT NULL,
  event_date         TEXT NOT NULL,
  category           TEXT NOT NULL,
  origin_variable_id TEXT REFERENCES variable_master(variable_id),
  headline           TEXT NOT NULL,
  magnitude_label    TEXT,
  persistence_label  TEXT,
  detection_method   TEXT,
  threshold_used     TEXT,
  confidence         TEXT NOT NULL,
  assumptions        TEXT,
  status             TEXT NOT NULL,
  last_updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_variable_links (
  event_id           TEXT NOT NULL REFERENCES economic_events(event_id),
  variable_id        TEXT NOT NULL REFERENCES variable_master(variable_id),
  role               TEXT NOT NULL,
  path_json          TEXT,
  expected_direction TEXT,
  lag_applied_days   INTEGER,
  note               TEXT,
  PRIMARY KEY (event_id, variable_id, role)
);

CREATE TABLE IF NOT EXISTS scenario_runs (
  scenario_id        TEXT PRIMARY KEY,
  name               TEXT NOT NULL,
  scenario_type      TEXT NOT NULL,
  created_at         TEXT NOT NULL,
  as_of_vintage      TEXT NOT NULL,
  horizon_label      TEXT NOT NULL,
  assumptions_json   TEXT NOT NULL,
  industry_scope_json TEXT,
  notes              TEXT,
  created_by         TEXT
);

CREATE TABLE IF NOT EXISTS scenario_results (
  result_id               TEXT PRIMARY KEY,
  scenario_id             TEXT NOT NULL REFERENCES scenario_runs(scenario_id),
  variable_id             TEXT REFERENCES variable_master(variable_id),
  industry_id             TEXT REFERENCES industry_master(industry_id),
  business_model_id       TEXT REFERENCES business_model_master(business_model_id),
  expected_direction      TEXT NOT NULL,
  estimated_magnitude     TEXT,
  magnitude_is_numeric    INTEGER NOT NULL DEFAULT 0,
  pathway_json            TEXT,
  confidence              TEXT NOT NULL,
  uncertainties           TEXT,
  invalidation_conditions TEXT,
  computed_at             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prediction_ledger (
  prediction_id             TEXT PRIMARY KEY,
  event_id                  TEXT REFERENCES economic_events(event_id),
  scenario_id               TEXT REFERENCES scenario_runs(scenario_id),
  industry_id               TEXT REFERENCES industry_master(industry_id),
  claim                     TEXT NOT NULL,
  expected_direction        TEXT,
  indicator                 TEXT NOT NULL,
  horizon_date              TEXT NOT NULL,
  probability               REAL,
  expected_magnitude        TEXT,
  assumptions               TEXT,
  confirmation_indicators   TEXT,
  falsification_condition   TEXT NOT NULL,
  evidence_class            TEXT NOT NULL DEFAULT 'forecast',
  confidence                TEXT NOT NULL,
  date_created              TEXT NOT NULL,
  review_date               TEXT NOT NULL,
  status                    TEXT NOT NULL,
  information_set_vintage   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_outcomes (
  outcome_id         TEXT PRIMARY KEY,
  prediction_id      TEXT NOT NULL REFERENCES prediction_ledger(prediction_id),
  actual_outcome     TEXT,
  actual_value       REAL,
  actual_source      TEXT,
  direction_correct  INTEGER,
  magnitude_error    TEXT,
  timing_error       TEXT,
  false_positive     INTEGER,
  false_negative     INTEGER,
  error_note         TEXT,
  reviewed_at        TEXT,
  reviewed_by        TEXT
);

CREATE TABLE IF NOT EXISTS evidence_registry (
  evidence_id     TEXT PRIMARY KEY,
  applies_to_type TEXT NOT NULL,
  applies_to_id   TEXT NOT NULL,
  evidence_class  TEXT NOT NULL,
  citation        TEXT NOT NULL,
  url             TEXT,
  accessed_on     TEXT,
  notes           TEXT,
  last_updated_at TEXT NOT NULL
);
