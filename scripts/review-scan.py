"""Gate runtime findings against the scope reviewed in docs/security.md."""

import json
import sys
from collections import Counter
from pathlib import Path

reviewed = set(Path(__file__).with_name("reviewed-high.txt").read_text().splitlines())
results = json.loads(Path(sys.argv[1]).read_text())["Results"]
if not {"debian", "python-pkg"} <= {result["Type"] for result in results}:
    sys.exit("Missing Debian or Python scan results")
blocked = False
for result in results:
    findings = result.get("Vulnerabilities", [])
    print(result["Type"], dict(Counter(item["Severity"] for item in findings)))
    for item in findings:
        severity = item["Severity"]
        if severity not in {"HIGH", "CRITICAL"}:
            continue
        key = f"{item['VulnerabilityID']} {item['PkgName']} {item['InstalledVersion']}"
        if (
            severity == "HIGH"
            and result["Type"] == "debian"
            and key in reviewed
            and not item.get("FixedVersion")
        ):
            continue
        print("Review required:", severity, key, "fix:", item.get("FixedVersion", "unlisted"))
        blocked = True
sys.exit(int(blocked))
