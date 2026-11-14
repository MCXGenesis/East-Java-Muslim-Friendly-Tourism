INSTALL spatial;
INSTALL httpfs;
LOAD spatial;
LOAD httpfs;
SET s3_region='us-west-2';

CREATE OR REPLACE TABLE jatim AS
SELECT id, names.primary AS name, geometry, bbox
FROM read_parquet('s3://overturemaps-us-west-2/release/2026-10-21.0/theme=divisions/type=division_area/*.parquet')
WHERE country = 'ID' AND region = 'ID-JI' AND subtype = 'region';

SELECT * FROM jatim;  -- check what came back

SET variable xmin = (SELECT min(bbox.xmin) FROM jatim);
SET variable xmax = (SELECT max(bbox.xmax) FROM jatim);
SET variable ymin = (SELECT min(bbox.ymin) FROM jatim);
SET variable ymax = (SELECT max(bbox.ymax) FROM jatim);
SET variable boundary = (SELECT ST_Union_Agg(geometry) FROM jatim);

COPY (
  SELECT
    id,
    names.primary AS name,
    basic_category,
    taxonomy.primary AS category,
    confidence,
    operating_status,
    addresses[1].freeform AS address,
    phones,
    websites,
    geometry
  FROM read_parquet('s3://overturemaps-us-west-2/release/2026-10-21.0/theme=places/type=place/*', hive_partitioning=1)
  WHERE bbox.xmin > getvariable('xmin') AND bbox.xmax < getvariable('xmax')
    AND bbox.ymin > getvariable('ymin') AND bbox.ymax < getvariable('ymax')
    AND ST_Intersects(getvariable('boundary'), geometry)
    AND list_contains(taxonomy.hierarchy, 'food_and_drink')
) TO 'jatim_food.parquet';

COPY (
    SELECT
        * EXCLUDE (geometry),
        ST_AsText(geometry) AS geometry
    FROM read_parquet('jatim_food.parquet')
) TO 'jatim_food.csv'
(
    HEADER,
    DELIMITER ',',
    QUOTE '"',
    ESCAPE '"'
);