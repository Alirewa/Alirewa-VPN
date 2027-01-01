#!/usr/bin/env bash
# Starts the two sites with Docker and checks that they answer and are isolated.
set -euo pipefail
cd "$(dirname "$0")/../examples"
trap 'docker compose down -v >/dev/null 2>&1' EXIT
docker compose up -d --quiet-pull
for p in 3001 3002; do for _ in $(seq 20); do curl -fsS http://127.0.0.1:$p/ &>/dev/null && break; sleep 1; done; done
curl -fsS http://127.0.0.1:3001/ | grep -q company-site
curl -fsS http://127.0.0.1:3002/ | grep -q blog
! docker compose exec -T company-site wget -q -T 3 -O- http://blog/ 2>/dev/null
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'
# the same thing the panel does for a site with an image
sudo bash ../install.sh site-run 3005 nginx:1.28-alpine 80
for _ in $(seq 20); do curl -fsS http://127.0.0.1:3005/ &>/dev/null && break; sleep 1; done
curl -fsS http://127.0.0.1:3005/ | grep -qi nginx
sudo bash ../install.sh site-stop 3005
! curl -fsS -m 3 http://127.0.0.1:3005/ 2>/dev/null
echo "SITES OK"
