-- Catalog DB roles (design §5.2, G-6). Run once per PostgreSQL cluster, as a superuser:
--   psql -v owner_password=... -v app_password=... -f deploy/sql/roles.sql
-- Then create the database owned by verimu_owner:
--   CREATE DATABASE verimu_catalog OWNER verimu_owner;
-- then create the music player's role (deploy/sql/reader_role.sql),
-- and run `verimu catalog db upgrade`.

-- Owns the schema and runs migrations.
CREATE ROLE verimu_owner LOGIN PASSWORD :'owner_password';

-- Used by the pipeline and the curator app: SELECT and INSERT on history tables,
-- UPDATE only on working tables, no DELETE or TRUNCATE anywhere (granted by migrations).
CREATE ROLE verimu_app LOGIN PASSWORD :'app_password';
