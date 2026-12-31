# Financial REST API (development)

Base: `/api/v1/billing`. Use the [manual API bearer token](manual-entry.md)
over a trusted transport. All routes use the same token, with access to all
streams. Query parameters `unit` and `channel` default to configured values.
Specify a unit if none is configured. These are stream identifiers, not
authorization boundaries. Use consistent spelling; streams may precede meters.

| Method | Relative path | Purpose |
|---|---|---|
| GET | /summary | BRL, local date, active tariff, current estimate, marginal tier, last closed cycle and pending items |
| GET | /pending | Closed cycle IDs awaiting invoices, discrepancies, conflicts and unlinked evidence |
| GET, POST | /tariffs | All tariff versions in effective order; add one version |
| GET, POST | /cycles | Newest first with reconciliation; register an explicit period |
| GET | /cycles/{id} | Evidence, selected source and cents, ambiguity and signed differences |
| GET | /cycles/{id}/preview | Unique current provider charge, never creates an invoice |
| GET | /providers/history?reference=... | All provider revisions for the URL-encoded reference from the preview or evidence |
| GET, POST | /invoices | All revisions ordered by reference and revision; create revision 1 |
| PUT | /invoices/{revision} | Append the next revision for the same body reference |

## Synthetic requests

POST /tariffs (exact decimal strings, not JSON floats; empty tiers for fixed only):

```json
{"name":"Sample","effective":"2025-01-01","fixed_cents":0,"tiers":[
  {"upper_m3":"10","rate_brl":"5.20"},
  {"upper_m3":"20","rate_brl":"8.00"},
  {"upper_m3":null,"rate_brl":"11.00"}
]}
```

POST /cycles: `{"start":"2025-01-10","end":"2025-02-10"}`. Use the returned
ID. The closing reading belongs to this cycle. Reading days are local dates.
The current estimate starts at an explicitly open cycle or the last closing
date; it does not create a projected cycle. It covers known readings only,
not a forecast. Volume is in mL, remaining tier capacity in m³ and the marginal
rate in BRL/m³. At a tier boundary the rate is for the next increment.
Unknown amounts are null, not zero. See [calculation rules](billing.md).

GET the preview, show its value and wait for explicit confirmation. POST
/invoices with a stable, non-sensitive reference, for example:

```json
{"reference":"sample-01","cycle_id":1,"amount_cents":5200,
 "competence":"2025-03-01","due":"2025-03-10","average":false}
```

Only reference and integer BRL cents are required. Omit cycle_id to leave
an invoice unmatched. Competence uses the first day of the invoice month.
PUT /invoices/2 with the same reference and the **full** corrected body;
omitting the link unlinks it. Identical replays are safe. Read the highest
revision per reference for current state. Multiple active invoice references
for one cycle require review, not addition. No financial statistics are sent.

Errors: 401 invalid token, 503 API disabled, 404 unknown cycle or missing
preview, 409 conflicting revision, overlapping cycle, tariff conflict or
ambiguous preview, 422 invalid input. An unavailable estimate is reported in
current_error or evidence.estimate_error and does not suppress actual charges.
