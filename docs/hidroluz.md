# Hidroluz adapter

The optional worker polls the [customer portal](https://www.hidroluzportal.com.br/) at 08:00 local time by default in 0.2.0 (in development). It is disabled in both Compose configurations. An enabled worker sends credentials to the provider. Only enable it with an authorized account and after reviewing the provider's terms.

## Configuration

1. Select the correct account, unit and channel. Register one active installation with the exact serial, including leading zeros, or use the reserved value `serial-pending` to request automatic binding. Reuse an existing provisional installation.
2. Keep the credentials in a private JSON file outside the build context with string fields `login` and `senha`. Grant read access to the application's container UID 10001 only as needed. Do not place credentials in Compose, source control, logs or examples. Never distribute HAR files. They can contain passwords and session data.
3. For development, set WMT_DEV_UNIT, WMT_DEV_CHANNEL, WMT_DEV_HIDROLUZ_ENABLED=true and WMT_HIDROLUZ_SECRET_PATH to the private file path. Set WMT_DEV_HIDROLUZ_SCHEDULE and WMT_DEV_TIMEZONE for the daily slot. Production uses WMT_ instead of WMT_DEV_. See [diagnostics and upgrade instructions](diagnostics.md). Use separate credentials and files per environment.
4. Combine the base file with compose.hidroluz.yaml. Validate the development configuration using `docker compose -f compose.dev.yaml -f compose.hidroluz.yaml config -q`. The overlay mounts a single read-only file at /run/secrets/hidroluz.json. Direct runs may override WMT_HIDROLUZ_CREDENTIALS_FILE. Use a test account for live validation. Do not enable production outputs during testing.
5. Check application logs for poll errors or conflicts. The readings API lists accepted observations with source PROVIDER. Disable the worker and recreate the development application if the login flow changes.

## Initial serial association

On a successful poll, the worker checks all distinct serials in the detail tables before filtering dates. A single serial resolves `serial-pending` atomically on the selected installation. Even a page containing only pre-installation periods can identify the meter. Those readings remain excluded. The installation ID, revisions and historical baseline stay intact. A serial already assigned to an overlapping installation is rejected.

With several candidates the worker logs `multiple_serials_require_confirmation` and leaves the provisional record untouched. Confirm the correct device before using Tracker.bind_serial on that meter ID. There is no interactive selection screen. For a known serial the worker imports exact matches only and warns if the serial disappears or another serial has newer data. A replacement requires explicit review.

## Scope and limitations

The worker sends one HTTPS form POST per poll with certificate verification, no redirects and no proxy environment inheritance. It parses only the initial HTML response. It does not navigate pagination, Google/Facebook login, CAPTCHA or multi-factor challenges. Login failures, invalid credentials files and layout changes produce warnings and wait for the next daily slot. A separate live check verified login, serial binding and replay in disposable databases. Both the captured DD/MM/YY and live YYYY-MM-DD period formats are supported. Automated tests still use synthetic data only.

Only the current physical index is submitted. The previous index and usage are a consistency check and are stored with the period start and continuous-flow flag in the reading metadata. The period end is the external identifier within a meter and adapter. The portal gives a date only. The adapter uses noon in America/Sao_Paulo and marks the time estimated. Future estimates and periods ending before installation are skipped. Retired meters are outside this worker's scope.

Replaying a page does not duplicate readings. A changed period, reset, register decrease or disagreement is reported for review. Existing history is never overwritten automatically. The worker warns on newly accepted continuous-flow flags. This is a provider indication, not an independent leak detector. Release 0.2.0 does not import costs. See [ADR 0012](decisions/0012-hidroluz.md).

## Credential file example

Use the [synthetic template](../examples/hidroluz/credentials.example.json) as a reference. Edit only the private copy at `private/hidroluz.json`. Set `WMT_HIDROLUZ_SECRET_PATH=./private/hidroluz.json` in the local untracked .env file. The JSON is plaintext. Protect its parent directory (0700) and grant only the owner and the container UID access to the file. On Linux with setfacl available, use `setfacl -m u:10001:r-- private/hidroluz.json` on an owner-only file. Editors that replace files on save can drop this ACL. Recheck access after editing and recreate the application container when rotating a bind-mounted file.

The portal login selects the account. The serial selects the meter inside that account. Even a single-meter account can include a previous installation after a replacement. Serial matching keeps readings from different registers out of the same installation.

## Individual costs (development, stage 9.5)

The same login response contains summary and detail tables. Match one distinct
detail per closing date and verify its volume against the summary. Only Valor
Consumo is parsed as BRL cents (zero allowed, at most two decimal places).
Neither allocation nor total is stored. Missing summaries leave readings intact.
Unexpected layouts are logged; invalid amounts, ambiguous matches and overlapping
cycles require review. Never infer a charge from a chart or filename.

New and replayed eligible readings can both receive a charge. The first accepted
charge creates or reuses the exact measurement cycle. A changed amount appends
a revision under the serial and closing date, preserving any subsequent manual
cycle assignment. Missing rows never delete evidence. Reading and financial
writes are separate: the next replay can finish a partial import. Reading
counters do not count financial revisions. No Energy costs are published yet.
