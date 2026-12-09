-- Reference DDL for the pilot warehouse. `pilot.py setup --execute` runs the SHOW first and
-- only issues the CREATE when the warehouse does not exist; an existing warehouse is reported
-- and left unchanged. AUTO_SUSPEND is set per run by `pilot.py run` (Run 1: 120, Run 2: 300).
SHOW WAREHOUSES LIKE 'SCAR_PILOT_XS_WH';

CREATE WAREHOUSE SCAR_PILOT_XS_WH WITH
  WAREHOUSE_TYPE = 'STANDARD'
  WAREHOUSE_SIZE = 'XSMALL'
  AUTO_SUSPEND = 120
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE
  STATEMENT_TIMEOUT_IN_SECONDS = 120
  STATEMENT_QUEUED_TIMEOUT_IN_SECONDS = 120
  COMMENT = 'SCAR warehouse telemetry pilot (dedicated, X-Small)';
