# Financial REST API (development)

Base: `/api/v1/billing`. Use the [manual API bearer token](manual-entry.md)
over a trusted transport. All routes use the same token, with access to all
streams. Query parameters `unit` and `channel` default to configured values.
Specify a unit if none is configured. These are stream identifiers, not
authorization boundaries. Use consistent spelling; streams may precede meters.

| Method | Relative path | Purpose |
|---|---|---|
| GET | /summary | BRL, local date, active tariff, current estimate, marginal tier, last closed cycle and pending items |
| GET | /costs | Compact read-only dashboard: current estimate, marginal tier and up to 12 closed cycles, newest first |
| GET | /pending | Closed cycle IDs awaiting invoices, discrepancies, conflicts and unlinked evidence |
| GET, POST | /tariffs | All tariff versions in effective order; add one version |
| GET | /tariffs/overview | Local as_of date, active plan or null, and all versions newest first, including scheduled ones |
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

## Home Assistant Costs tab (development)

Copy [costs-package.yaml](../examples/home-assistant/costs-package.yaml) and
[costs.yaml](../examples/home-assistant/costs.yaml) alongside the manual entry
examples. Include the former as a separate Home Assistant package. Set the
reachable API address, reuse the private `wmt_authorization` secret and select
the same unit and channel as MQTT. Add this view to the dashboard's views list:

```yaml
  - title: Custos
    path: custos
    icon: mdi:cash
    cards:
      - !include costs.yaml
```

Verify that the REST sensor is named `sensor.wmt_costs` or adjust the cards.
The cards use native Markdown and a single authenticated snapshot every five
minutes. No MQTT or HACS dependency. The sensor exposes financial history to HA;
restrict access accordingly. The snapshot excludes document references and
individual reading timestamps. Amounts are integer cents and volumes mL.
The date column is the measurement end date, not the invoice month.
Only estimates with a closing reading supply complete volume and estimate
columns. A partial selected estimate is labeled; missing data is not zero.
The difference is invoice minus provider for the same cycle, not a difference
between independent latest MQTT sensors.

## Home Assistant Invoicing tab (development)

Install [invoices-package.yaml](../examples/home-assistant/invoices-package.yaml)
as a separate package alongside Costs. Replace all lab URLs with the same
trusted WMT instance, using its configured unit and channel. Reuse the local
authorization secret. Place [invoices.yaml](../examples/home-assistant/invoices.yaml)
beside the dashboard and add this view:

```yaml
  - title: Faturamento
    path: faturamento
    icon: mdi:receipt-text
    cards:
      - !include invoices.yaml
```

Use **Atualizar ciclos**, select a period and **Carregar ciclo**. The selector
shows pending and billed periods, newest first. Loading discards unsaved edits.
Enter the individual charge in reais (comma or dot, no grouping, at most two
decimal places), optional competence (YYYY-MM), optional due date (YYYY-MM-DD)
and the average-billing flag. **Usar valor Hidroluz** only copies a matched
individual amount. Check the amount against the invoice, then explicitly
confirm **Registrar fatura** or **Corrigir fatura**. A correction submits the
entire form as a new revision. Blank optional fields clear previous values.

Refresh the list after saving. REST sensors may take up to five minutes to
reflect updates. If a request times out, reload before retrying. The form
uses one invoice per cycle and a stable cycle-based reference for new entries.
Resolve competing documents or unmatched invoices via REST, not by creating
another invoice. The helpers and notifications are shared across HA sessions:
restrict access to trusted operators and edit from one session at a time.

## Home Assistant Tariffs tab (development)

Install [tariffs-package.yaml](../examples/home-assistant/tariffs-package.yaml)
as a separate package alongside Costs. Replace both lab URLs, use the same
configured unit and channel, and reuse the local authorization secret.
Copy [tariffs.yaml](../examples/home-assistant/tariffs.yaml) beside the
dashboard and add this view:

```yaml
  - title: Tarifas
    path: tarifas
    icon: mdi:cash-cog
    cards:
      - !include tariffs.yaml
```

Check the REST sensor ID `sensor.wmt_tariffs`. The active version follows the
WMT timezone. Future versions appear in history as scheduled. The sensor polls
every five minutes. Copying uses a fresh read, replaces the shared form fields
and clears the effective date. It never writes a plan. Review all fields and
confirm **Cadastrar nova tarifa** to create a version. Use one editor at a time.

Enter an ISO date, a fixed fee in BRL (up to two decimal places) and optional
increasing cumulative limits in m³ with rates in BRL/m³. Use comma or dot
without grouping. Leave both tiers blank for a fixed fee, or leave only the
last limit blank for an unlimited final tier. Plans with more than two tiers
are displayed but never truncated for copying; manage them via REST.

Replaying an identical plan is safe. Different values at an existing effective
date are rejected. Retroactive versions affect estimates; changes inside a
cycle require review. No invoice or provider amount is rewritten.

## Financial alerts (development)

Include [billing-alerts.yaml](../examples/home-assistant/billing-alerts.yaml)
as a separate HA package alongside the updated Costs package. It uses the
`alerts` attribute of `sensor.wmt_costs`, not a separate login or MQTT topic.
The API includes cycle IDs for the full closed history, not just the 12 visible
rows. No document references or amounts appear in persistent notifications.

- New unambiguous provider cycles trigger one notice per refresh, including
  equal amounts in different cycles. Reloading the same evidence does not.
- Invoice versus provider discrepancies and missing applicable tariffs
  produce persistent warnings that clear when resolved.
- A change between known marginal tiers in the same cycle triggers a notice.
  Starting a new cycle is not a tier change.
- The Invoicing tab offers a reminder toggle (off on first install). When
  enabled it checks immediately and daily at 09:00 HA local time. Edit the
  time trigger and card label together to change it. Reminders clear when
  disabled or no closed cycles await an invoice.

The first valid snapshot after startup or unavailability establishes a
baseline for transitions. Changes between polls or during downtime may not
produce event notifications. Review the dashboard for the current state.
