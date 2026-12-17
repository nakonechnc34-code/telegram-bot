-- Russian role/office comparisons must not depend on database LC_CTYPE.
-- Mirror Python str.split() whitespace; trim AFTER collapsing all separators.
CREATE OR REPLACE FUNCTION wokker_medbook_label(value TEXT) RETURNS TEXT
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT btrim(regexp_replace(
        translate(coalesce(value, ''),
                  'ABCDEFGHIJKLMNOPQRSTUVWXYZАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ',
                  'abcdefghijklmnopqrstuvwxyzабвгдеёжзийклмнопрстуфхцчшщъыьэюя') COLLATE "C",
        U&'[\0009-\000D\001C-\0020\0085\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]+',
        ' ', 'g'))
$$;

-- Also used by the existing catalogue-change revocation trigger (064).
CREATE OR REPLACE FUNCTION wokker_specialist_position(value TEXT) RETURNS BOOLEAN
LANGUAGE sql IMMUTABLE AS $$
    SELECT wokker_medbook_label(value) COLLATE "C" = 'специалист по стандартам'
$$;
