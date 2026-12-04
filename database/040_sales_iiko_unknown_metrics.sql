-- OLAP revenue buckets do not carry independently verified check or discount metrics.
ALTER TABLE sales_records ALTER COLUMN quantity DROP NOT NULL;
