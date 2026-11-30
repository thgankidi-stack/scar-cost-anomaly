# Security policy

## Scope and design
- SCAR v0.1 **never executes remediation**. `scar.remediation.engine.execute()` raises
  `UnauthorizedRemediationError` unconditionally; the only mode accepted by configuration is `DRY_RUN`;
  `scar remediate` refuses to run without `--dry-run`. Rendered SQL is for human review.
- Snowflake access is read-only against `SNOWFLAKE.ACCOUNT_USAGE`, plus writes to the isolated
  `SCAR_RESEARCH_DB` database. The setup script creates no grants to PUBLIC.
- Credentials are read from a named connection, an OAuth token file or environment variables; they are
  never logged, written to artifacts or committed. `.env` is git-ignored; `.env.example` has no values.
- Identifiers interpolated into SQL (`RUN_TAG`) are validated against `[A-Za-z0-9_-]`.
- Synthetic query IDs are prefixed `SYN-` so they cannot be confused with Snowflake query IDs.
- The test suite scans tracked files for private keys, password literals, GitHub tokens, AWS secrets and
  JWT-like strings.

## Operating recommendations
- Use a least-privilege role (e.g. a custom role with `IMPORTED PRIVILEGES` limited to the needed
  SNOWFLAKE database roles, and ownership of `SCAR_RESEARCH_DB` only), not ACCOUNTADMIN.
- Keep `SCAR_RESEARCH_WH` at X-Small with `AUTO_SUSPEND = 60`.
- Review `sql/setup/99_teardown.sql` before running it (irreversible).

## Reporting a vulnerability
Please open a private security advisory in the GitHub repository (Security → Advisories) rather than a
public issue. Include affected version, reproduction steps and impact.
