# Releases

## 0.2.0 — Diagnostics

[Release run](https://github.com/renatoccosta/water-meter-tracker/actions/runs/52859446071). Both published architectures passed the scan policy. ARM64 startup and the production upgrade were verified.

Pinned image: `ghcr.io/renatoccosta/water-meter-tracker@sha256:03eaa7f44f613354b1c71ea1cfda4dcf7efbb6452b77a76c1e187409c141ff9b`.

[Diagnostics](diagnostics.md) adds authenticated status reporting, MQTT Discovery,
scheduled and on-demand Hidroluz checks, and Home Assistant alerts.
Before upgrading, test a SQLite backup restore. Migration `0005_diagnostics`
requires a pre-upgrade snapshot for rollback to 0.1.0. Use the matching HA examples.

## First release — [0.1.0](https://github.com/renatoccosta/water-meter-tracker/releases/tag/v0.1.0) (2026-12-29)

[Release run](https://github.com/renatoccosta/water-meter-tracker/actions/runs/52537977117) at `280671e`. Anonymous ARM64 pull and isolated startup verified. Both published platforms passed the scan policy.

Pinned image: `ghcr.io/renatoccosta/water-meter-tracker@sha256:b6886a2d38372a83cc751b9e1982ad0606a725da7c54b797de4caaf9d8d0d15c`.

The release supports versioned readings, manual REST entry, historical archive binding,
optional Hidroluz polling, MQTT Discovery and external Home Assistant water statistics.
Statistics are derived from SQLite. No Energy preferences are changed by the application.

## Verify before publishing

- Review tracked files **and history** for secrets, personal exports and author metadata
  before the first public push. Ignore rules do not protect previously committed data.
  The initial filename and common credential pattern checks found no matches for private
  exports or tokens. This is not a comprehensive secret or dependency audit.
- Run `docker build --target checks .` and `sh scripts/check-runtime.sh`.
  The latter builds the runtime, starts only a new container without external networking,
  published ports or mounts, and checks UID, migrations, health and default API denial.
  It stops its own disposable container. The [first native CI run](https://github.com/renatoccosta/water-meter-tracker/actions/runs/52529416245) passed 49 tests and the isolated runtime check on each architecture.
- After approval, push the reviewed branch **without tags**. Confirm both native CI jobs
  pass on the intended commit. Local ARM64 results do not validate AMD64.
- Review dependency and image vulnerability findings before release. Check the release
  version against the project metadata and review third-party redistribution terms (project license: MIT).

## Publication (separate approval)

Pushing the matching stable tag (initially `v0.1.0`) triggers publication, not a dry run.
Manual publication also requires selecting a matching tag. Both paths require CI.
Verify the GHCR package visibility, pull access and both architectures with
`docker buildx imagetools inspect ghcr.io/renatoccosta/water-meter-tracker:0.2.0`.
Record the manifest digest. Do not move released tags. Nothing deploys automatically.

## Production (separate approval)

1. Check the loopback port, reserve independent storage and use the reviewed image
   digest in WMT_IMAGE with [production Compose](../compose.yaml). Never merge the dev file.
   Back up the original archive and take a consistent SQLite backup before startup
   migrations. Verify restore on a separate copy. Record previous settings and image.
2. Start with integrations off. Check health, database identity and the selected unit.
   Keep the API on loopback, use a dedicated API token and protect the environment file.
   Docker administrators can inspect environment values. Use read-only credential
   overlays for [outputs](integrations.md) and [Hidroluz](hidroluz.md).
   Prefer encrypted transports. Enable one integration at a time and avoid parallel writers.
3. Follow the [Energy checklist](history.md#energy-cutover-checklist). Visual confirmation
   of the development series does not replace independent historical total validation.
   Keep the old source available and never count both series together.
4. On discrepancies, suspend the new writers, preserve new readings for reconciliation,
   restore the previous Energy selection and, if needed, roll back to the previous
   image and compatible database copy. On first install leave the old system in service.
   Do not purge Recorder or overwrite the failed database.

## Runtime security review (2026-12-29)

The release candidate uses a digest-pinned Python 3.13 slim Trixie base. The previous
Bookworm image triggered critical findings for [SQLite](https://security-tracker.debian.org/tracker/CVE-2025-7458)
and [zlib](https://security-tracker.debian.org/tracker/CVE-2023-45853). Debian says
the affected minizip code was not built from Bookworm zlib, but its SQLite version
was affected. Both are fixed in Trixie. The runtime also omits pip and ensurepip;
build and test tools stay in separate stages.

Trivy 0.77.0 scanned a single-platform ARM64 Docker archive (vulnerability scanner).
No critical or Python package findings remained. Debian reported 53 high package
findings (16 distinct IDs, up from 19 high package findings on Bookworm), 80 medium,
71 low and 31 unknown. No fixed package version was listed. Re-scan both architectures
and check the [risk assessment and automated gate](security.md) before publication.
These counts are not evidence that all affected code paths are reachable.
