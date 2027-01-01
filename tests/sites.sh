#!/usr/bin/env bash
# Starts the two sites with Docker and checks that they answer and are isolated.
set -euo pipefail
cd "$(dirname "$0")/../sites"
trap 'docker compose down -v >/dev/null 2>&1; rm -f .env' EXIT
# http:// keeps Caddy from asking for real certificates in the test
printf 'SITE1_DOMAIN=http://one.test\nSITE2_DOMAIN=http://two.test\n' >.env
docker compose up -d --quiet-pull
for _ in $(seq 20); do curl -fsS -H 'Host: two.test' http://127.0.0.1/ &>/dev/null && break; sleep 1; done
curl -fsS -H 'Host: one.test' http://127.0.0.1/ | grep -q site1
curl -fsS -H 'Host: two.test' http://127.0.0.1/ | grep -q site2
! docker compose exec -T site1 wget -q -T 3 -O- http://site2/ 2>/dev/null
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
echo "SITES OK"
