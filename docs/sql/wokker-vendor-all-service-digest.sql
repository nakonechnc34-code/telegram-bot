-- Isolated, private Vendor union V2 aggregate; no reinterpretation of V1 rows.
-- No data from alert seen/dispatch history. No raw review IDs.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_snapshot_all(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  observed_at timestamptz NOT NULL,
  PRIMARY KEY(report_date,start_date,end_date),
  CHECK (end_date BETWEEN start_date AND start_date+6 AND end_date<report_date AND start_date>=report_date-31),
  CHECK ((observed_at AT TIME ZONE 'Europe/Moscow')::date=report_date)
);
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.daily_counts_all(
  report_date date NOT NULL,
  start_date date NOT NULL,
  end_date date NOT NULL,
  restaurant_key text NOT NULL CHECK (char_length(restaurant_key) BETWEEN 1 AND 100),
  source_date date NOT NULL,
  low_count integer NOT NULL CHECK (low_count BETWEEN 0 AND 2000),
  high_count integer NOT NULL CHECK (high_count BETWEEN 0 AND 2000),
  all_count integer NOT NULL CHECK (all_count BETWEEN 0 AND 2000),
  CHECK (source_date BETWEEN start_date AND end_date),
  CHECK (low_count+high_count<=all_count),
  FOREIGN KEY(report_date,start_date,end_date) REFERENCES wokker_vendor_reviews.daily_snapshot_all(report_date,start_date,end_date) ON DELETE CASCADE,
  PRIMARY KEY(report_date,start_date,end_date,restaurant_key,source_date)
);
ALTER TABLE wokker_vendor_reviews.daily_snapshot_all ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.daily_counts_all ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.daily_snapshot_all,wokker_vendor_reviews.daily_counts_all FROM PUBLIC;
COMMIT;
