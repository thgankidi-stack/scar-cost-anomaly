-- SCAR warehouse telemetry pilot: one burst. Executed 4x per run by pilot.py.
WITH fixture AS (
    SELECT ROW_NUMBER() OVER (ORDER BY SEQ4()) AS row_id
    FROM TABLE(GENERATOR(ROWCOUNT => 2000000))
)
SELECT MOD(row_id, 32) AS segment_id,
       COUNT(*) AS row_count,
       SUM(MOD(HASH(row_id), 10000)) AS checksum
FROM fixture
GROUP BY segment_id
ORDER BY segment_id;
