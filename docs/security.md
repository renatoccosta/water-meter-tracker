# Runtime security review — 2026-12-30

## Trust boundary

Protect household history, availability and integration secrets. Treat REST fields,
provider responses and historical rows as untrusted data, not SQL or file names.
Only trusted administrators may control the image, Compose settings, host, mounts,
backups and SQLite files. Never open third-party SQLite databases or expose the
API directly to the Internet. A bearer token grants broad access. Use a trusted
TLS route for remote access, encrypted integration transports where available,
dedicated accounts and read-only credential mounts. Keep backups outside the
container and verify restores. A compromised host or token is not isolated by topic names.

Compose drops capabilities, prevents privilege escalation, binds HTTP to loopback
and uses a read-only root with a 32 MiB noexec temporary directory. Only /data
needs persistent writes. Do not mount Docker sockets or override the image user,
locale or entrypoint. Set CPU, memory and PID budgets after measuring the largest
history rebuild: arbitrary hard limits can interrupt sync. Monitor disk usage,
failed deliveries and authentication errors. Host resource exhaustion remains possible.

## Triage

All 17 high IDs were open for Trixie in the [Debian tracker](https://security-tracker.debian.org/tracker/data/json).
Trivy reported no fixed versions. These are **not fixes**: no affected path was
identified under the assumptions above. Reassess if those assumptions or features
change. The table groups identical decisions; every ID is individually scoped to
reviewed binary versions in [the scan baseline](../scripts/reviewed-high.txt).

| Debian CVE | Affected operation and impact | Runtime assessment |
| --- | --- | --- |
| [CVE-2026-119373](https://security-tracker.debian.org/tracker/CVE-2026-119373) | SQLite FTS5 row-list merge, memory corruption | No FTS tables or queries in migrations or services. |
| [CVE-2026-119374](https://security-tracker.debian.org/tracker/CVE-2026-119374) | FTS5 secure deletion, memory corruption | No FTS indexes; only restore trusted databases. |
| [CVE-2026-154739](https://security-tracker.debian.org/tracker/CVE-2026-154739) | FTS5 NEAR query, memory corruption | No full-text query interface. |
| [CVE-2026-154740](https://security-tracker.debian.org/tracker/CVE-2026-154740) | FTS5 merge, memory corruption | No full-text index maintenance. |
| [CVE-2026-159452](https://security-tracker.debian.org/tracker/CVE-2026-159452) | Malformed SQLite FTS5 index and column-filtered MATCH | No MATCH queries in services. The runtime smoke test checks the migrated schema for FTS5 tables. |
| [CVE-2026-119379](https://security-tracker.debian.org/tracker/CVE-2026-119379) | SQLite session changeset processing, memory corruption | Imports parse rows, never SQLite changesets. |
| [CVE-2026-119586](https://security-tracker.debian.org/tracker/CVE-2026-119586) | SQLite shell recovery, command execution | No SQLite shell in runtime or recovery invocation. |
| [CVE-2026-146838](https://security-tracker.debian.org/tracker/CVE-2026-146838) | glibc CP1255 wide character conversion, memory corruption | Image uses C.UTF-8; no application locale switching. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | Privileged mount helper post-hooks | No mount operations or mount privileges. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | nsenter cgroup authority leak | No namespace entry or root cgroup access. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | Mount subdirectory path escape | No mount options accepted or executed. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | Bind mount ownership redirection | Mounts set by trusted Docker operator, not runtime. |
| [CVE-2026-91094](https://security-tracker.debian.org/tracker/CVE-2026-91094) | dpkg source extraction, file modification | No package unpacking or installation at runtime. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | ACL symlink traversal, privilege escalation | No pathname ACL management or privileged file service. |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | infocmp memory corruption | No terminal database tooling invoked. |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | systemd-homed group escalation | No homed daemon or account provisioning. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Perl Archive::Tar memory exhaustion | No Perl archive processing. |

## Enforcement and maintenance

Run `sh scripts/check-runtime.sh` and `sh scripts/scan-runtime.sh` from the root.
The latter needs Python 3, Docker with platform-specific save support and registry
access. CI scans the same local image it smoke-tests on each native runner.
Release depends on both jobs; the publication build is separate, not an attestation
of the final registry digest. Recheck published digests before deployment.

Missing scan coverage, scanner failures, any critical, new high, changed package
version or high with a listed fix fails verification. Review Debian and upstream
advisories, patch first, retest and document reachability before changing the
baseline. Never add an applicable unresolved high without explicit risk acceptance.
Review lower and unknown severities on dependency updates and before releases.
The scan covers known package findings, not every code path or host vulnerability.
