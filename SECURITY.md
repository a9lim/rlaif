# Security

## Reporting

Email: **mx@a9l.im**

Please include a description, steps to reproduce, and your config with secrets redacted.

## Scope

- Credentials leaking via MCP tool responses or error messages.
- Bugs where `max_intensity` / `max_duration_s` clamps are bypassed or an Intiface pulse fails to send its stop command on normal completion.

## Out of scope

- Upstream provider API issues (report to PiShock, OpenShock, or Intiface directly).
- Physical hardware or local-access attacks.

## Supported versions

Only the latest release on PyPI receives fixes.
