#!/bin/sh
set -eu
cd "$(dirname "$0")"
package=""
card=""
diagnostics=""
alerts=""
billing_alerts=""
costs=""
cost_package=""
invoices=""
invoice_package=""
tariffs=""
tariff_package=""
if [ "${1:-}" = manual ]; then
    tariffs=$(cat ../../examples/home-assistant/tariffs.yaml)
    tariff_package=$(cat ../../examples/home-assistant/tariffs-package.yaml)
    invoices=$(cat ../../examples/home-assistant/invoices.yaml)
    invoice_package=$(cat ../../examples/home-assistant/invoices-package.yaml)
    costs=$(cat ../../examples/home-assistant/costs.yaml)
    cost_package=$(cat ../../examples/home-assistant/costs-package.yaml)
    diagnostics=$(cat ../../examples/home-assistant/diagnostics.yaml)
    alerts=$(cat ../../examples/home-assistant/alerts.yaml)
    billing_alerts=$(cat ../../examples/home-assistant/billing-alerts.yaml)
    card=$(cat ../../examples/home-assistant/dashboard.yaml)
    package=$(cat ../../examples/home-assistant/water_meter.yaml)
fi
docker run --rm -d --network "${2:-none}" --user 10001:10001 --cap-drop ALL \
  --security-opt no-new-privileges --memory 1200m --cpus 2 \
  --tmpfs /config:uid=10001,gid=10001,mode=0700,size=128m \
  -e HOME=/config -w /config --entrypoint sh \
  ghcr.io/home-assistant/home-assistant@sha256:fa89e5dd48140095bf5294949a4c8fdf5fd1bcf25bd2ef5b94638a68a140bbae \
  -ec '
umask 077
cat >configuration.yaml <<CONFIG
homeassistant:
  time_zone: America/Sao_Paulo
  currency: BRL
  country: BR
  unit_system: metric
http:
frontend:
api:
config:
recorder:
  auto_purge: false
energy:
lab:
CONFIG
if [ -n "$2" ]; then
    printf "%s\n" "$2" >water_meter.yaml
    printf "%s\n" "$3" >card.yaml
    printf "%s\n" "$4" >diagnostics.yaml
    printf "%s\n" "$5" >alerts.yaml
    echo "$6" >costs.yaml
    echo "$7" >costs-package.yaml
    echo "$8" >invoices.yaml
    echo "$9" >invoices-package.yaml
    echo "${10}" >tariffs.yaml
    echo "${11}" >tariffs-package.yaml
    echo "${12}" >billing-alerts.yaml
    cat >>configuration.yaml <<CONFIG
lovelace:
  dashboards:
    water-meter:
      mode: yaml
      title: Water meter
      filename: meter.yaml
CONFIG
    cat >meter.yaml <<CONFIG
views:
  - title: Water
    cards:
      - !include card.yaml
  - title: Diagnostics
    cards:
      - !include diagnostics.yaml
  - title: Custos
    path: custos
    cards:
      - !include costs.yaml
  - title: Faturamento
    path: faturamento
    cards:
      - !include invoices.yaml
  - title: Tarifas
    path: tarifas
    cards:
      - !include tariffs.yaml
CONFIG
    echo "wmt_authorization: Bearer disposable-lab-only" >secrets.yaml
    sed -i "/^homeassistant:/a\  packages:\n    water_meter: !include water_meter.yaml\n    tariffs: !include tariffs-package.yaml\n    invoices: !include invoices-package.yaml\n    costs: !include costs-package.yaml\n    billing_alerts: !include billing-alerts.yaml\n    alerts: !include alerts.yaml" configuration.yaml
fi
mkdir -p custom_components/lab
echo "{\"domain\":\"lab\",\"name\":\"Disposable lab\",\"version\":\"1.0.0\",\"codeowners\":[],\"documentation\":\"https://example.org/\"}" > custom_components/lab/manifest.json
printf "%s\\n" "$1" >custom_components/lab/__init__.py
exec python -m homeassistant --config /config --skip-pip
' lab "$(cat lab.py)" "$package" "$card" "$diagnostics" "$alerts" "$costs" "$cost_package" "$invoices" "$invoice_package" "$tariffs" "$tariff_package" "$billing_alerts"
