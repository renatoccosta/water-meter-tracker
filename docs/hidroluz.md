# Hidroluz adapter

The optional worker polls the [customer portal](https://www.hidroluzportal.com.br/) at startup and every 24 hours by default. It is disabled in both Compose configurations. An enabled worker sends credentials to the provider. Only enable it with an authorized account and after reviewing the provider's terms.

## Configuration

1. Register an active installation with the exact physical serial displayed in the portal, including leading zeros. Select its unit and channel. A temporary staging serial cannot match. Do not create a second overlapping installation or select a different stream just to bypass a mismatch.
2. Keep the credentials in a private JSON file outside the build context with string fields `login` and `senha`. Grant read access to the application's container UID 10001 only as needed. Do not place credentials in Compose, source control, logs or examples. Never distribute HAR files. They can contain passwords and session data.
3. For development, set WMT_DEV_UNIT, WMT_DEV_CHANNEL, WMT_DEV_HIDROLUZ_ENABLED=true and WMT_HIDROLUZ_SECRET_PATH to the private file path. The optional WMT_DEV_HIDROLUZ_INTERVAL_SECONDS defaults to 86400 and must be at least 3600. Production uses WMT_UNIT, WMT_CHANNEL, WMT_HIDROLUZ_ENABLED and WMT_HIDROLUZ_INTERVAL_SECONDS. Use separate credentials and files per environment.
4. Combine the base file with compose.hidroluz.yaml. Validate the development configuration using `docker compose -f compose.dev.yaml -f compose.hidroluz.yaml config -q`. The overlay mounts a single read-only file at /run/secrets/hidroluz.json. Direct runs may override WMT_HIDROLUZ_CREDENTIALS_FILE. Use a test account for live validation. Do not enable production outputs during testing.
5. Check application logs for poll errors or conflicts. The readings API lists accepted observations with source PROVIDER. Disable the worker and recreate the development application if the login flow changes.

## Scope and limitations

The worker sends one HTTPS form POST per poll with certificate verification, no redirects and no proxy environment inheritance. It parses only the initial HTML response. It does not navigate pagination, Google/Facebook login, CAPTCHA or multi-factor challenges. Login failures, invalid credentials files and layout changes produce warnings and wait for the next interval. A successful offline parser test cannot confirm live authentication.

Only the current physical index is submitted. The previous index and usage are a consistency check and are stored with the period start and continuous-flow flag in the reading metadata. The period end is the external identifier within a meter and adapter. The portal gives a date only. The adapter uses noon in America/Sao_Paulo and marks the time estimated. Future estimates and periods ending before installation are skipped. Retired meters are outside this worker's scope.

Replaying a page does not duplicate readings. A changed period, reset, register decrease or disagreement is reported for review. Existing history is never overwritten automatically. The worker warns on newly accepted continuous-flow flags. This is a provider indication, not an independent leak detector. No costs are imported. See [ADR 0012](decisions/0012-hidroluz.md).
