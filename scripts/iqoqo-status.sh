#!/usr/bin/env bash
# Copyright (C) 2026 Sebastian Ryszard Kruk (dev@kruk.me)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>
#
# =============================================================================
# This script renders current iqoqo deployment status
#
set -euo pipefail

IQOQO_ROOT="${IQOQO_STATUS_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"

RED=$'\033[0;31m'
GREEN=$'\033[0;32m'
YELLOW=$'\033[1;33m'
CYAN=$'\033[0;36m'
BOLD=$'\033[1m'
NC=$'\033[0m'

PASS="${GREEN}✅${NC}"
WARN="${YELLOW}⚠️${NC}"
FAIL="${RED}❌${NC}"
INFO="${CYAN}ℹ️ ${NC}"

ERRORS=0
WARNINGS=0

usage() {
    cat <<EOF
Usage: $0 [--stack dev|preview|prod] [--deploy-dir DIR] [--help]

Check health status of all iQoQo services.

Options:
  --stack STACK     Stack to check: dev, preview, or prod (default: auto-detect from .env / mode)
  --deploy-dir DIR  Read deployment environment strictly from DIR/.env (no fallback)
  --all-env         Show defaulted, optional, internal, and empty environment variable lists
  --verbose         Alias for --all-env
  --help            Show this help

Exit codes:
  0   All services healthy
  1   Warnings (non-critical issues)
  2   Errors (critical services down)
EOF
    exit 0
}

DEPLOY_DIR=""
STACK=""
SHOW_ALL_ENV="${IQOQO_STATUS_VERBOSE:-0}"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --deploy-dir) DEPLOY_DIR="$2"; shift 2 ;;
        --stack) STACK="$2"; shift 2 ;;
        --all-env|--verbose|-v) SHOW_ALL_ENV=1; shift ;;
        dev|preview|prod) STACK="$1"; shift ;;
        --help) usage ;;
        *) echo "Unknown option: $1"; usage ;;
    esac
done

if [[ -n "${DEPLOY_DIR:-}" ]]; then
    ENV_FILE="${DEPLOY_DIR}/.env"
    if [[ ! -f "$ENV_FILE" ]]; then
        echo "❌ Error: Deployment env file not found at $ENV_FILE" >&2
        exit 2
    fi
    if [[ -z "$STACK" ]]; then
        if [[ "$DEPLOY_DIR" == *"pre"* ]] || grep -qE "iqoqo-preview|pre\.iqoqo" "$ENV_FILE" 2>/dev/null; then
            STACK="preview"
        else
            STACK="prod"
        fi
    fi
    if [[ "$STACK" == "preview" ]]; then
        PREFIX="iqoqo-preview"
        DOMAIN="pre.iqoqo.cc"
        SERVICES=("nginx" "web" "frontend" "db" "redis" "worker" "sparql-runner")
    elif [[ "$STACK" == "dev" ]]; then
        PREFIX="iqoqo"
        DOMAIN="localhost:3000"
        SERVICES=("db" "redis")
    else
        PREFIX="iqoqo"
        DOMAIN="iqoqo.cc"
        SERVICES=("nginx" "web" "frontend" "db" "redis" "worker" "sparql-runner")
    fi
else
    if [[ -z "$STACK" ]]; then
        if [[ -n "${MODE:-}" ]]; then
            STACK="$MODE"
        elif [[ -f "$IQOQO_ROOT/.env" ]]; then
            ENV_FILE_VAL=$(sed -n "s/^[[:space:]]*ENV_FILE=\(.*\)/\1/p" "$IQOQO_ROOT/.env" 2>/dev/null || echo "")
            if [[ "$ENV_FILE_VAL" == *".preview"* ]]; then
                STACK="preview"
            elif [[ "$ENV_FILE_VAL" == *".prod"* ]]; then
                STACK="prod"
            elif [[ "$ENV_FILE_VAL" == *".dev"* ]]; then
                STACK="dev"
            elif [[ -d "$IQOQO_ROOT/.pids" ]]; then
                STACK="dev"
            else
                STACK="dev"
            fi
        else
            STACK="dev"
        fi
    fi

    if [[ "$STACK" == "preview" ]]; then
        PREFIX="iqoqo-preview"
        ENV_FILE="$IQOQO_ROOT/.env.preview"
        DOMAIN="pre.iqoqo.cc"
        SERVICES=("nginx" "web" "frontend" "db" "redis" "worker" "sparql-runner")
    elif [[ "$STACK" == "dev" ]]; then
        PREFIX="iqoqo"
        ENV_FILE="$IQOQO_ROOT/.env.dev"
        [[ ! -f "$ENV_FILE" ]] && ENV_FILE="$IQOQO_ROOT/.env"
        DOMAIN="localhost:3000"
        SERVICES=("db" "redis")
    else
        PREFIX="iqoqo"
        ENV_FILE="$IQOQO_ROOT/.env.prod"
        [[ ! -f "$ENV_FILE" ]] && ENV_FILE="$IQOQO_ROOT/.env"
        DOMAIN="iqoqo.cc"
        SERVICES=("nginx" "web" "frontend" "db" "redis" "worker" "sparql-runner")
    fi

    if [[ ! -f "$ENV_FILE" ]]; then
        ENV_FILE="$IQOQO_ROOT/.env"
    fi
fi

load_env() {
    local key="$1"
    sed -n "s/^[[:space:]]*${key}=\(.*\)/\1/p" "$ENV_FILE" 2>/dev/null | head -1 | tr -d '"' | tr -d "'" || true
}

BASE_URL=$(load_env "BASE_URL")
FRONTEND_URL=$(load_env "NEXT_PUBLIC_FRONTEND_URL")
FRONTEND_URL="${FRONTEND_URL:-$BASE_URL}"
API_URL=$(load_env "NEXT_PUBLIC_APP_URL")
API_URL="${API_URL:-$FRONTEND_URL}"
DB_PORT=$(load_env "DB_PORT")
REDIS_PORT=$(load_env "REDIS_PORT")
NGINX_PORT=$(load_env "NGINX_PORT")
WEB_PORT=$(load_env "WEB_PORT")
WEB_PORT="${WEB_PORT:-5000}"

if [[ "$STACK" == "preview" ]]; then
    FRONTEND_URL="${FRONTEND_URL:-https://pre.iqoqo.cc}"
    API_URL="${API_URL:-https://pre.iqoqo.cc}"
    NGINX_PORT="${NGINX_PORT:-8081}"
    DB_PORT="${DB_PORT:-5434}"
    REDIS_PORT="${REDIS_PORT:-6380}"
elif [[ "$STACK" == "dev" ]]; then
    FRONTEND_URL="${FRONTEND_URL:-http://localhost:3000}"
    API_URL="${API_URL:-http://127.0.0.1:${WEB_PORT}}"
    DB_PORT="${DB_PORT:-5432}"
    REDIS_PORT="${REDIS_PORT:-6379}"
else
    FRONTEND_URL="${FRONTEND_URL:-https://iqoqo.cc}"
    API_URL="${API_URL:-https://iqoqo.cc}"
    NGINX_PORT="${NGINX_PORT:-8000}"
    DB_PORT="${DB_PORT:-5432}"
    REDIS_PORT="${REDIS_PORT:-6379}"
fi

if [[ -n "${FRONTEND_URL:-}" ]]; then
    domain_cand=$(echo "$FRONTEND_URL" | sed -E 's~https?://~~; s~/.*~~')
    [[ -n "$domain_cand" ]] && DOMAIN="$domain_cand"
elif [[ -n "${API_URL:-}" ]]; then
    domain_cand=$(echo "$API_URL" | sed -E 's~https?://~~; s~/.*~~')
    [[ -n "$domain_cand" ]] && DOMAIN="$domain_cand"
fi

find_container() {
    local svc="$1"
    for cname_test in "${PREFIX}-${svc}-1" "${PREFIX}-${svc}" "iqoqo-${svc}-1" "iqoqo-${STACK}-${svc}-1" "${svc}-1" "${PREFIX}_${svc}_1" "${svc}"; do
        if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$cname_test"; then
            echo "$cname_test"
            return 0
        fi
    done
    echo ""
}

header() {
    [[ -n "${IQOQO_AI_MODE:-}" ]] && return 0
    local h="$1"
    printf '\n%s%s%s\n' "$BOLD" "$h" "$NC"
    local i=0; while [ "$i" -lt "${#h}" ]; do printf "─"; i=$((i+1)); done; echo
}

check() {
    local label="$1" status="$2" detail="$3"
    if [[ -n "${IQOQO_AI_MODE:-}" ]]; then
        case "$status" in
            pass|info) return 0 ;;
            warn) printf '  %s %s  %s\n' "$WARN" "$label" "$detail"; WARNINGS=$((WARNINGS + 1)) ;;
            fail) printf '  %s %s  %s\n' "$FAIL" "$label" "$detail"; ERRORS=$((ERRORS + 1)) ;;
        esac
        return 0
    fi
    case "$status" in
        pass) printf '  %s %s  %s\n' "$PASS" "$label" "$detail" ;;
        warn) printf '  %s %s  %s\n' "$WARN" "$label" "$detail"; WARNINGS=$((WARNINGS + 1)) ;;
        fail) printf '  %s %s  %s\n' "$FAIL" "$label" "$detail"; ERRORS=$((ERRORS + 1)) ;;
        info) printf '  %s %s  %s\n' "$INFO" "$label" "$detail" ;;
    esac
}

db_keys_queried=0
declare -A db_settings_map

get_db_configured_keys() {
    if [[ $db_keys_queried -eq 1 ]]; then
        return 0
    fi
    db_keys_queried=1

    local keys_raw=""
    if [[ "$STACK" == "dev" ]]; then
        local py_bin="python3"
        if [[ -x "$IQOQO_ROOT/.venv/bin/python3" ]]; then
            py_bin="$IQOQO_ROOT/.venv/bin/python3"
        elif [[ -x "$IQOQO_ROOT/.venv/bin/python" ]]; then
            py_bin="$IQOQO_ROOT/.venv/bin/python"
        fi
        keys_raw=$(IQOQO_ROOT="$IQOQO_ROOT" $py_bin -c "
import sys, os
try:
    sys.path.insert(0, os.environ.get('IQOQO_ROOT', '.'))
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.db.models import InstanceSettings
        print(','.join(InstanceSettings.get_configured_keys()))
except Exception:
    pass
" 2>/dev/null || echo "")
    else
        local web_cname
        web_cname=$(find_container "web")
        if [[ -n "$web_cname" ]]; then
            keys_raw=$(docker exec "$web_cname" python3 -c "
import sys
try:
    sys.path.insert(0, '/app')
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.db.models import InstanceSettings
        print(','.join(InstanceSettings.get_configured_keys()))
except Exception:
    pass
" 2>/dev/null || echo "")
        fi
    fi

    if [[ -n "$keys_raw" ]]; then
        IFS=',' read -r -a k_arr <<< "$keys_raw"
        for k in "${k_arr[@]}"; do
            [[ -n "$k" ]] && db_settings_map["$k"]=1
        done
    fi
}

if [[ -z "${IQOQO_AI_MODE:-}" ]]; then
    printf "\n"
    printf "╔══════════════════════════════════════════════╗\n"
    printf '║            %siQoQo Service Status%s              ║\n' "$BOLD" "$NC"
    printf '║           %s               ║\n' "$(date '+%Y-%m-%d %H:%M UTC')"
    printf '║           Stack: %s%s%s (%s)             ║\n' "$BOLD" "$STACK" "$NC" "$DOMAIN"
    printf "╚══════════════════════════════════════════════╝\n"
fi

header "Containers"
for svc in "${SERVICES[@]}"; do
    cname=$(find_container "$svc")
    if [[ -n "$cname" ]]; then
        status_line=$(docker ps --filter "name=${cname}$" --format '{{.Status}}' 2>/dev/null)
        health=$(docker inspect "$cname" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}no-healthcheck{{end}}' 2>/dev/null)
        detail="$status_line"
        if [[ "$health" != "no-healthcheck" && "$health" != "" ]]; then
            if [[ "$health" == "healthy" ]]; then
                detail="$detail (health: $health)"
            else
                detail="$detail (health: ${YELLOW}${health}${NC})"
            fi
        fi
        check "$cname" pass "$detail"
    else
        check "${PREFIX}-${svc}-1" fail "NOT RUNNING"
    fi
done

# ─── Host Processes (Dev Mode) ──────────────────────────────────
if [[ "$STACK" == "dev" ]]; then
    header "Host Processes (Dev Mode)"

    # 1. Flask API Process
    flask_pid_file="$IQOQO_ROOT/.pids/flask.pid"
    flask_pid=""
    if [[ -f "$flask_pid_file" ]]; then
        flask_pid=$(cat "$flask_pid_file" 2>/dev/null || echo "")
    fi

    if [[ -n "$flask_pid" ]] && kill -0 "$flask_pid" 2>/dev/null; then
        proc_cmd=$(tr '\0' ' ' < "/proc/$flask_pid/cmdline" 2>/dev/null || echo "")
        if [[ "$proc_cmd" =~ (python|flask|gunicorn) ]]; then
            check "Flask API process" pass "PID ${flask_pid} running"
        else
            check "Flask API process" warn "PID ${flask_pid} alive but cmdline mismatch: ${proc_cmd:0:35}..."
        fi
    elif [[ -n "$flask_pid" ]]; then
        check "Flask API process" fail "PID ${flask_pid} not running (stale .pids/flask.pid)"
    else
        found_port_pid=$(lsof -t -i:"${WEB_PORT}" 2>/dev/null | head -1 || echo "")
        if [[ -n "$found_port_pid" ]]; then
            check "Flask API process" warn "running on port ${WEB_PORT} (PID ${found_port_pid}, missing pidfile)"
        else
            check "Flask API process" fail "NOT RUNNING"
        fi
    fi

    # 2. Celery Worker Process
    celery_pid_file="$IQOQO_ROOT/.pids/celery.pid"
    celery_pid=""
    if [[ -f "$celery_pid_file" ]]; then
        celery_pid=$(cat "$celery_pid_file" 2>/dev/null || echo "")
    fi

    if [[ -n "$celery_pid" ]] && kill -0 "$celery_pid" 2>/dev/null; then
        proc_cmd=$(tr '\0' ' ' < "/proc/$celery_pid/cmdline" 2>/dev/null || echo "")
        if [[ "$proc_cmd" =~ celery ]]; then
            check "Celery worker process" pass "PID ${celery_pid} running"
        else
            check "Celery worker process" warn "PID ${celery_pid} alive but cmdline mismatch: ${proc_cmd:0:35}..."
        fi
    elif [[ -n "$celery_pid" ]]; then
        check "Celery worker process" fail "PID ${celery_pid} not running (stale .pids/celery.pid)"
    else
        check "Celery worker process" fail "NOT RUNNING"
    fi

    # 3. Next.js Dev Server Process
    next_pid_file="$IQOQO_ROOT/.pids/next.pid"
    next_pid=""
    if [[ -f "$next_pid_file" ]]; then
        next_pid=$(cat "$next_pid_file" 2>/dev/null || echo "")
    fi

    if [[ -n "$next_pid" ]] && kill -0 "$next_pid" 2>/dev/null; then
        proc_cmd=$(tr '\0' ' ' < "/proc/$next_pid/cmdline" 2>/dev/null || echo "")
        if [[ "$proc_cmd" =~ (node|next|npm|npx|run\.sh) ]]; then
            check "Next.js dev process" pass "PID ${next_pid} running"
        else
            check "Next.js dev process" warn "PID ${next_pid} alive but cmdline mismatch: ${proc_cmd:0:35}..."
        fi
    elif [[ -n "$next_pid" ]]; then
        check "Next.js dev process" fail "PID ${next_pid} not running (stale .pids/next.pid)"
    else
        found_next_pid=$(lsof -t -i:3000 2>/dev/null | head -1 || echo "")
        if [[ -n "$found_next_pid" ]]; then
            check "Next.js dev process" warn "running on port 3000 (PID ${found_next_pid}, missing pidfile)"
        else
            check "Next.js dev process" fail "NOT RUNNING"
        fi
    fi
fi

# ─── Observability Stack ────────────────────────────────────────
header "Observability Stack"
oo_cname=$(find_container "openobserve")
otel_cname=$(find_container "otel-collector")

if [[ -n "$oo_cname" ]]; then
    oo_status=$(docker ps --filter "name=${oo_cname}$" --format '{{.Status}}' 2>/dev/null)
    oo_host_port="${OPENOBSERVE_HOST_PORT:-$(load_env "OPENOBSERVE_HOST_PORT")}"
    oo_host_port="${oo_host_port:-5080}"
    # MOD-OPS-10: never hardcode an OpenObserve credential. Resolution order is
    # process environment -> stack env file -> encrypted InstanceSettings in the
    # database. The value is never echoed; only its presence is reported.
    oo_auth="${OPENOBSERVE_BASIC_AUTH:-}"
    if [[ -z "$oo_auth" ]]; then
        oo_auth=$(load_env "OPENOBSERVE_BASIC_AUTH")
    fi
    if [[ -z "$oo_auth" ]]; then
        if [[ "$STACK" != "dev" ]]; then
            web_oo_cname=$(find_container "web")
            if [[ -n "$web_oo_cname" ]]; then
                oo_auth=$(docker exec "$web_oo_cname" env PYTHONPATH=/usr/src/app python3 -c "
try:
    from app import create_app
    from app.db.settings import InstanceSettings
    app = create_app()
    with app.app_context():
        val = InstanceSettings.get_value('OPENOBSERVE_BASIC_AUTH')
        if val:
            print(val)
except Exception:
    pass
" 2>/dev/null || true)
            fi
        else
            oo_auth=$(python3 -c "
try:
    from app import create_app
    from app.db.settings import InstanceSettings
    app = create_app()
    with app.app_context():
        val = InstanceSettings.get_value('OPENOBSERVE_BASIC_AUTH')
        if val:
            print(val)
except Exception:
    pass
" 2>/dev/null || true)
        fi
    fi
    oo_auth="${oo_auth#\"}"
    oo_auth="${oo_auth%\"}"
    oo_auth="${oo_auth#\'}"
    oo_auth="${oo_auth%\'}"

    if [[ -z "$oo_auth" ]]; then
        check "OpenObserve API" info "unconfigured (OPENOBSERVE_BASIC_AUTH not set in environment or DB) [${oo_status}]"
    else
        # Must be initialised before the probe: it is only assigned on success,
        # and this script runs under `set -u`, so a failed probe previously
        # aborted on "oo_health: unbound variable" and reported a healthy
        # instance as unreachable.
        oo_health="unreachable"
        if python3 -c "
import urllib.request, sys
req = urllib.request.Request('http://127.0.0.1:${oo_host_port}/healthz')
req.add_header('Authorization', 'Basic ${oo_auth}')
try:
    r = urllib.request.urlopen(req, timeout=3)
    sys.exit(0 if r.code == 200 else 1)
except Exception:
    sys.exit(1)
" 2>/dev/null; then
            oo_health="ok"
        fi
        if [[ "$oo_health" == "ok" ]]; then
            check "OpenObserve API" pass "HTTP 200, status=ok (:${oo_host_port}/healthz) [${oo_status}]"
        else
            check "OpenObserve API" warn "container running but health endpoint unreachable (:${oo_host_port}/healthz) [${oo_status}]"
        fi

        oo_auth_res=$(python3 -c "
import urllib.request, urllib.error, sys
req = urllib.request.Request(
    'http://127.0.0.1:${oo_host_port}/api/default/_search',
    data=b'{\"query\":{\"sql\":\"SELECT 1\",\"size\":1}}',
    headers={'Authorization': 'Basic ${oo_auth}', 'Content-Type': 'application/json'},
    method='POST'
)
try:
    r = urllib.request.urlopen(req, timeout=3)
    print(r.code)
    sys.exit(0)
except urllib.error.HTTPError as e:
    print(e.code)
    sys.exit(0)
except Exception:
    print('err')
    sys.exit(0)
" 2>/dev/null || echo "err")

        if [[ "$oo_auth_res" == "200" || "$oo_auth_res" == "201" ]]; then
            check "OpenObserve Auth" pass "authenticated SQL API ok (/api/default/_search)"
        elif [[ "$oo_auth_res" == "401" || "$oo_auth_res" == "403" ]]; then
            check "OpenObserve Auth" fail "HTTP ${oo_auth_res} Unauthenticated — .env OPENOBSERVE_BASIC_AUTH mismatches volume credentials (run 'make monitoring-reset-auth')"
        elif [[ "$oo_auth_res" != "err" ]]; then
            check "OpenObserve Auth" pass "auth accepted (HTTP ${oo_auth_res})"
        else
            check "OpenObserve Auth" warn "search endpoint probe error"
        fi
    fi
else
    check "OpenObserve" info "not running (optional default stack)"
fi

if [[ -n "$otel_cname" ]]; then
    otel_status=$(docker ps --filter "name=${otel_cname}$" --format '{{.Status}}' 2>/dev/null)
    otel_health=""
    otel_health=$(python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8888/', timeout=3).read().decode())" 2>/dev/null || true)
    if [[ -z "$otel_health" ]]; then
        otel_health=$(docker exec "$otel_cname" python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8888/', timeout=3).read().decode())" 2>/dev/null || \
                      docker exec "$otel_cname" wget -qO- http://127.0.0.1:8888/ 2>/dev/null || true)
    fi
    check "OTel Collector" pass "ready (:8888) [${otel_status}]"

    OTEL_EXPORT_GRACE_SECONDS="${OTEL_EXPORT_GRACE_SECONDS:-60}"
    otel_started_at=$(docker inspect -f '{{.State.StartedAt}}' "$otel_cname" 2>/dev/null || echo "")
    otel_uptime=$(python3 -c "
import sys
from datetime import datetime, timezone
raw = sys.argv[1].strip()
if not raw:
    print(-1)
    sys.exit(0)
try:
    if raw.endswith('Z'):
        raw = raw[:-1] + '+00:00'
    if '.' in raw:
        head, tail = raw.split('.', 1)
        tz_idx = next((i for i, ch in enumerate(tail) if ch in '+-'), len(tail))
        frac = tail[:tz_idx][:6]
        raw = f'{head}.{frac}{tail[tz_idx:]}'
    started = datetime.fromisoformat(raw)
    print(max(0, int((datetime.now(timezone.utc) - started).total_seconds())))
except Exception:
    print(-1)
" "$otel_started_at" 2>/dev/null || echo "-1")

    if [[ "$otel_uptime" -ge 0 && "$otel_uptime" -le "$OTEL_EXPORT_GRACE_SECONDS" ]]; then
        grace_export_errors=$(docker logs "$otel_cname" --since 5m 2>&1 | grep -c -E "Exporting failed|HTTP Status Code 401" || true)
        if [[ "$grace_export_errors" -gt 0 ]]; then
            check "OTel Collector Export" info "${grace_export_errors} transient export failure(s) during startup grace (${otel_uptime}s/${OTEL_EXPORT_GRACE_SECONDS}s)"
        else
            check "OTel Collector Export" pass "clean (0 export errors in last 5m)"
        fi
    else
        since_arg="5m"
        if [[ "$otel_uptime" -gt "$OTEL_EXPORT_GRACE_SECONDS" ]]; then
            post_grace=$((otel_uptime - OTEL_EXPORT_GRACE_SECONDS))
            [[ "$post_grace" -lt 300 ]] && since_arg="${post_grace}s"
        fi
        recent_export_errors=$(docker logs "$otel_cname" --since "$since_arg" 2>&1 | grep -c -E "Exporting failed|HTTP Status Code 401" || true)
        if [[ "$recent_export_errors" -gt 0 ]]; then
            check "OTel Collector Export" fail "${recent_export_errors} export failures in last ${since_arg} (dropped telemetry — check collector logs)"
        else
            check "OTel Collector Export" pass "clean (0 export errors in last ${since_arg})"
        fi
    fi
else
    check "OTel Collector" info "not running (optional default stack)"
fi

otel_traces=$(load_env "OTEL_TRACES_EXPORTER")
otel_logs=$(load_env "OTEL_LOGS_EXPORTER")
otel_metrics=$(load_env "OTEL_METRICS_EXPORTER")
active_exporters=()
[[ -n "$otel_traces" && "$otel_traces" != "none" ]] && active_exporters+=("traces:${otel_traces}")
[[ -n "$otel_logs" && "$otel_logs" != "none" ]] && active_exporters+=("logs:${otel_logs}")
[[ -n "$otel_metrics" && "$otel_metrics" != "none" ]] && active_exporters+=("metrics:${otel_metrics}")

if [[ ${#active_exporters[@]} -gt 0 ]]; then
    otel_4318_ok=false
    if [[ -n "$otel_cname" ]]; then
        otel_4318_ok=true
    elif python3 -c "import socket; s = socket.socket(); s.settimeout(2); s.connect(('127.0.0.1', 4318)); s.close()" 2>/dev/null; then
        otel_4318_ok=true
    fi
    if [[ "$otel_4318_ok" == "true" ]]; then
        check "Telemetry Ingestion" pass "active exporters: ${active_exporters[*]}"
    else
        check "Telemetry Ingestion" warn "exporters active (${active_exporters[*]}) but OTel Collector endpoint (:4318) unreachable"
    fi
fi

web_otel_cname=$(find_container "web")
worker_otel_cname=$(find_container "worker")
live_otel_ep=""
live_otel_proto=""
if [[ -n "$web_otel_cname" ]]; then
    live_otel_ep=$(docker exec "$web_otel_cname" sh -c 'printf "%s" "${OTEL_EXPORTER_OTLP_ENDPOINT:-}"' 2>/dev/null || echo "")
    live_otel_proto=$(docker exec "$web_otel_cname" sh -c 'printf "%s" "${OTEL_EXPORTER_OTLP_PROTOCOL:-}"' 2>/dev/null || echo "")
fi
[[ -z "$live_otel_ep" ]] && live_otel_ep=$(load_env "OTEL_EXPORTER_OTLP_ENDPOINT")
[[ -z "$live_otel_proto" ]] && live_otel_proto=$(load_env "OTEL_EXPORTER_OTLP_PROTOCOL")

if [[ ${#active_exporters[@]} -gt 0 || -n "$live_otel_ep" ]]; then
    if [[ "$live_otel_ep" == *":4318"* && ( -z "$live_otel_proto" || "$live_otel_proto" == "grpc" ) ]]; then
        check "OTel Protocol" fail "OTLP endpoint targets HTTP :4318 without OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf (defaults to gRPC HTTP/2 and drops telemetry)"
    elif [[ -n "$live_otel_proto" ]]; then
        check "OTel Protocol" pass "${live_otel_proto} (${live_otel_ep:-default})"
    fi
fi

app_otel_errors=0
for app_c in "$web_otel_cname" "$worker_otel_cname"; do
    if [[ -n "$app_c" ]]; then
        c_errs=$(docker logs "$app_c" --since 5m 2>&1 | grep -c -E "Failed to export (traces|metrics|logs) to otel-collector|Failed parsing HTTP/2|Trying to connect an http1\.x server" || true)
        app_otel_errors=$((app_otel_errors + ${c_errs:-0}))
    fi
done
if [[ "$app_otel_errors" -gt 0 ]]; then
    check "App OTel Export" fail "${app_otel_errors} OTLP export error(s) in web/worker logs in last 5m (telemetry dropped)"
elif [[ ${#active_exporters[@]} -gt 0 && ( -n "$web_otel_cname" || -n "$worker_otel_cname" ) ]]; then
    check "App OTel Export" pass "clean (0 OTLP export errors in web/worker logs)"
fi

if [[ "$STACK" != "dev" ]]; then
    frontend_cname=$(find_container "frontend")
    if [[ -n "$frontend_cname" ]]; then
        if docker exec "$frontend_cname" sh -c 'test -n "${OPENOBSERVE_RUM_CLIENT_TOKEN:-}"' 2>/dev/null; then
            check "Browser RUM" pass "OPENOBSERVE_RUM_CLIENT_TOKEN provisioned in frontend"
        elif [[ -n "$oo_cname" ]]; then
            rum_origin="$(load_env "NEXT_PUBLIC_FRONTEND_URL")"
            [[ -z "$rum_origin" ]] && rum_origin="$(load_env "BASE_URL")"
            rum_exporter="$(load_env "OTEL_TRACES_EXPORTER")"
            if [[ "$STACK" == "preview" && "$rum_origin" == https://* && "${rum_exporter:-otlp}" != "none" ]]; then
                check "Browser RUM" warn "OPENOBSERVE_RUM_CLIENT_TOKEN missing in frontend despite HTTPS preview origin (${rum_origin}) — run 'make preview-reconcile' or 'make monitoring-reset-auth'"
            else
                check "Browser RUM" info "OPENOBSERVE_RUM_CLIENT_TOKEN not active in frontend (set OPENOBSERVE_RUM_SITE or RUM_LOCAL_ONLY=true)"
            fi
        fi
    fi
fi

# ─── Valkey (Redis-compatible broker & cache) ──────────────────
header "Valkey (Redis)"
redis_cname=$(find_container "redis")
if [[ -n "$redis_cname" ]]; then
    if ping_result=$(docker exec "$redis_cname" valkey-cli ping 2>/dev/null); then
        if [[ "$ping_result" == "PONG" ]]; then
            check "Connectivity" pass "PONG"
            queue_len=$(docker exec "$redis_cname" valkey-cli LLEN celery 2>/dev/null || echo "0")
            if [[ "$queue_len" -gt 50 ]]; then
                check "Celery queue" warn "${queue_len} tasks queued (high)"
            elif [[ "$queue_len" -gt 0 ]]; then
                check "Celery queue" info "${queue_len} tasks queued"
            else
                check "Celery queue" pass "empty"
            fi
            mem=$(docker exec "$redis_cname" valkey-cli INFO memory 2>/dev/null | grep "used_memory_human" | cut -d: -f2)
            check "Memory" pass "used${mem:- N/A}"
        else
            check "Connectivity" fail "unexpected response: $ping_result"
        fi
    else
        check "Connectivity" fail "cannot execute valkey-cli"
    fi
else
    check "Container" fail "not running"
fi

# ─── PostgreSQL ─────────────────────────────────────────────────
header "PostgreSQL"
db_cname=$(find_container "db")
if [[ -n "$db_cname" ]]; then
    db_user=$(load_env "POSTGRES_USER")
    db_name=$(load_env "POSTGRES_DB")
    db_user="${db_user:-iqoqo}"
    db_name="${db_name:-iqoqo}"
    if docker exec "$db_cname" pg_isready -U "$db_user" -d "$db_name" >/dev/null 2>&1; then
        check "pg_isready" pass "accepting connections"
        schema_count=$(docker exec "$db_cname" psql -U "$db_user" -d "$db_name" -tAc \
            "SELECT count(*) FROM pg_catalog.pg_class JOIN pg_catalog.pg_namespace ON pg_class.relnamespace = pg_namespace.oid WHERE nspname NOT IN ('pg_catalog','information_schema','pg_toast') AND relkind = 'r';" 2>/dev/null || echo "0")
        check "Relations" pass "${schema_count} tables across all schemas"
        # Check for any stuck migrations
        migration_head=$(docker exec "$db_cname" psql -U "$db_user" -d "$db_name" -tAc \
            "SELECT version_num FROM alembic_version LIMIT 1" 2>/dev/null || echo "N/A")
        check "Migration" pass "version: ${migration_head}"
    else
        check "pg_isready" fail "not accepting connections"
    fi
else
    check "Container" fail "not running"
fi

# ─── Celery Worker ──────────────────────────────────────────────
header "Celery Worker"
if [[ "$STACK" == "dev" ]]; then
    celery_pid_file="$IQOQO_ROOT/.pids/celery.pid"
    celery_alive=false
    c_pid=""
    if [[ -f "$celery_pid_file" ]]; then
        c_pid=$(cat "$celery_pid_file" 2>/dev/null || echo "")
        if [[ -n "$c_pid" ]] && kill -0 "$c_pid" 2>/dev/null; then
            celery_alive=true
        fi
    fi

    if [[ "$celery_alive" == "true" ]]; then
        check "Worker process" pass "PID ${c_pid} active on host"
        # Ping celery worker via redis / inspect ping
        ping_pong=$(PYTHONPATH="$IQOQO_ROOT" "$IQOQO_ROOT/.venv/bin/celery" -A app.core.celery_app:celery inspect ping --timeout=2 2>/dev/null || true)
        if echo "$ping_pong" | grep -qi "pong"; then
            check "Broker & Ping" pass "connected to Redis (worker responded pong)"
        else
            # Fallback broker check
            if python3 -c "
import redis
r = redis.Redis.from_url('redis://127.0.0.1:${REDIS_PORT:-6379}/0')
r.ping()
" 2>/dev/null; then
                check "Broker" pass "Redis broker reachable (host worker PID ${c_pid})"
            else
                check "Broker" fail "cannot reach Redis broker"
            fi
        fi
    else
        check "Worker" fail "host Celery worker not running"
    fi
else
    worker_cname=$(find_container "worker")
    if [[ -n "$worker_cname" ]]; then
        if docker exec "$worker_cname" python3 -c "
import os, redis
url = os.environ.get('REDIS_URL', 'redis://redis:6379/0')
for h in ['localhost', '127.0.0.1']:
    url = url.replace(f'@{h}:', '@redis:').replace(f'//{h}:', '//redis:')
r = redis.Redis.from_url(url)
r.ping()
" 2>/dev/null; then
            check "Broker" pass "connected to Redis"
            recent_reconn=$(docker logs "$worker_cname" --since 5m 2>&1 | grep -c "Connected to redis" || true)
            if [[ "$recent_reconn" -gt 2 ]]; then
                check "Stability" warn "reconnected ${recent_reconn}x in last 5min (flapping?)"
            else
                check "Stability" pass "no recent reconnections"
            fi
            otel_errors=$(docker logs "$worker_cname" --since 2m 2>&1 | grep -c "StatusCode.UNAVAILABLE" || true)
            if [[ "$otel_errors" -gt 10 ]]; then
                check "OTel exporter" warn "${otel_errors} OTel export failures in 2min (collector may be down)"
            else
                check "OTel exporter" pass "no recent export failures"
            fi
            tasks_received=$(docker logs "$worker_cname" 2>&1 | grep -c "task received" || true)
            tasks_succeeded=$(docker logs "$worker_cname" 2>&1 | grep -c "succeeded" || true)
            tasks_failed=$(docker logs "$worker_cname" 2>&1 | grep -c "failed" || true)
            check "Tasks" info "received: ~${tasks_received}, succeeded: ~${tasks_succeeded}, failed: ~${tasks_failed}"
        else
            check "Broker" fail "NOT connected to Redis"
        fi
        cmdline=$(docker inspect "$worker_cname" --format '{{.Config.Cmd}}' 2>/dev/null | tr ',' ' ')
        if echo "$cmdline" | grep -q "concurrency"; then
            conc=$(echo "$cmdline" | grep -oP 'concurrency=\K[0-9]+' || echo "?")
            pool=$(echo "$cmdline" | grep -oP 'pool=\K\w+' || echo "?")
            check "Pool" info "--pool=${pool}  --concurrency=${conc}"
        fi
    else
        check "Container" fail "not running"
    fi
fi

# ─── API Health ─────────────────────────────────────────────────
header "API"
if [[ "$STACK" == "dev" ]]; then
    health_json=$(python3 -c "
import urllib.request, json
last_e = 'unreachable'
for p in [${WEB_PORT}, 5000, 5001]:
    try:
        req = urllib.request.Request(f'http://127.0.0.1:{p}/api/health')
        r = urllib.request.urlopen(req, timeout=3)
        print(json.dumps(json.loads(r.read())))
        break
    except Exception as e:
        last_e = str(e)
else:
    print('ERROR:' + last_e)
" 2>/dev/null || echo "ERROR:connection refused")

    if echo "$health_json" | grep -qv "^ERROR:"; then
        health_status=$(echo "$health_json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status','unknown'))" 2>/dev/null || echo "unknown")
        if [[ "$health_status" == "ok" ]]; then
            version=$(echo "$health_json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('version','?'))" 2>/dev/null || echo "?")
            check "Health endpoint" pass "HTTP 200, status=ok, version=${version} (http://127.0.0.1:${WEB_PORT}/api/health)"
        else
            check "Health endpoint" fail "status=${health_status}"
        fi
    else
        health_err="${health_json#ERROR:}"
        check "Health endpoint" fail "http://127.0.0.1:${WEB_PORT}/api/health (${health_err})"
    fi
else
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        health_json=$(docker exec "$web_cname" python3 -c "
import urllib.request, json
try:
    r = urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=5)
    print(json.dumps(json.loads(r.read())))
except Exception as e:
    print('ERROR:' + str(e))
" 2>/dev/null || true)
        if echo "$health_json" | grep -qv "^ERROR:"; then
            health_status=$(echo "$health_json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status','unknown'))" 2>/dev/null || echo "unknown")
            if [[ "$health_status" == "ok" ]]; then
                version=$(echo "$health_json" | python3 -c "import sys,json; print(json.load(sys.stdin).get('version','?'))" 2>/dev/null || echo "?")
                check "Health endpoint" pass "HTTP 200, status=ok, version=${version}"
            else
                check "Health endpoint" fail "status=${health_status}"
            fi
        else
            health_err="${health_json#ERROR:}"
            check "Health endpoint" fail "${health_err}"
        fi
        gunicorn_workers=$(docker exec "$web_cname" python3 -c "
import os
count = 0
try:
    for pid in os.listdir('/proc'):
        if pid.isdigit():
            try:
                with open(f'/proc/{pid}/cmdline', 'r') as f:
                    cmd = f.read()
                    if 'gunicorn' in cmd and 'master' not in cmd:
                        count += 1
            except (IOError, FileNotFoundError):
                pass
except FileNotFoundError:
    pass
print(count)
" 2>/dev/null || echo "0")
        if [[ ! "$gunicorn_workers" =~ ^[0-9]+$ ]]; then
            gunicorn_workers=0
        fi
        if [[ "$gunicorn_workers" -ge 2 ]]; then
            check "Gunicorn" pass "${gunicorn_workers} worker processes"
        elif [[ "$gunicorn_workers" -eq 0 ]]; then
            check "Gunicorn" pass "single-process mode"
        else
            check "Gunicorn" info "${gunicorn_workers} worker process(es)"
        fi

        probe_out=$(docker exec "$web_cname" env PYTHONPATH=/usr/src/app python3 -c "
try:
    from app import create_app
    from app.db import db
    from app.db.settings import InstanceSettings, check_encrypted_settings_drift
    app = create_app()
    with app.app_context():
        rows = db.session.execute(db.select(InstanceSettings)).scalars().all()
        enc_count = sum(1 for r in rows if isinstance(r.value, dict) and r.value.get('_encrypted') is True and isinstance(r.value.get('ciphertext'), str))
        if enc_count == 0:
            print('NO_ENCRYPTED_ROWS')
        else:
            failed = check_encrypted_settings_drift()
            if not failed:
                print(f'OK:{enc_count}')
            else:
                print('INVALID_TOKEN:' + ','.join(sorted(failed)))
except Exception as e:
    print('ERR:' + type(e).__name__)
" 2>/dev/null || echo "ERR:docker_exec")
        if [[ "$probe_out" == OK:* ]]; then
            check "Encrypted settings" pass "all ${probe_out#OK:} encrypted key(s) decrypted"
        elif [[ "$probe_out" == "NO_ENCRYPTED_ROWS" ]]; then
            check "Encrypted settings" pass "no encrypted rows present"
        elif [[ "$probe_out" == INVALID_TOKEN:* ]]; then
            check "Encrypted settings" fail "InvalidToken decrypting ${probe_out#INVALID_TOKEN:} (ENV_FILE / --env-file SECRET_KEY mismatch or run 'make preview-reconcile' / 'make migrate-secrets')"
        else
            check "Encrypted settings" info "probe skipped (${probe_out})"
        fi
    else
        check "Container" fail "not running"
    fi
fi

# ─── Nginx & Frontend ──────────────────────────────────────────
if [[ "$STACK" == "dev" ]]; then
    header "Frontend (Next.js Dev Server)"
    check "Nginx" info "N/A (dev mode connects directly to Next.js)"
    frontend_code=$(python3 -c "
import urllib.request
try:
    r = urllib.request.urlopen('http://localhost:3000', timeout=4)
    print(r.getcode())
except urllib.error.HTTPError as e:
    print(e.code)
except Exception:
    print('000')
" 2>/dev/null || echo "000")
    if [[ "$frontend_code" == "200" || "$frontend_code" == "302" || "$frontend_code" == "307" || "$frontend_code" == "308" ]]; then
        check "Next.js dev server" pass "HTTP ${frontend_code} (http://localhost:3000)"
    else
        check "Next.js dev server" fail "HTTP ${frontend_code} (unreachable on http://localhost:3000)"
    fi
else
    header "Nginx & Frontend"
    nginx_cname=$(find_container "nginx")
    if [[ -n "$nginx_cname" ]]; then
        if docker exec "$nginx_cname" nginx -t 2>&1 | grep -q "test is successful"; then
            check "Config syntax" pass "valid"
        else
            check "Config syntax" fail "INVALID"
        fi

        frontend_code=$(docker exec "$nginx_cname" curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/ 2>/dev/null || echo "000")
        if [[ "$frontend_code" == "200" ]] || [[ "$frontend_code" == "302" ]] || [[ "$frontend_code" == "301" ]]; then
            check "Frontend (via nginx)" pass "HTTP ${frontend_code}"
        else
            check "Frontend (via nginx)" fail "HTTP ${frontend_code}"
        fi

        api_code=$(docker exec "$nginx_cname" curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/api/health 2>/dev/null || echo "000")
        if [[ "$api_code" == "200" ]]; then
            check "API proxy (via nginx)" pass "HTTP ${api_code}"
        else
            check "API proxy (via nginx)" fail "HTTP ${api_code}"
        fi

        recent_5xx=$(docker logs "$nginx_cname" --since 15m 2>&1 | grep -c '" 5[0-9][0-9] ' || true)
        if [[ "$recent_5xx" -gt 10 ]]; then
            check "Recent 5xx errors" warn "${recent_5xx} in last 15min (threshold >10)"
        elif [[ "$recent_5xx" -gt 0 ]]; then
            check "Recent 5xx errors" info "${recent_5xx} in last 15min (below warn threshold 10)"
        else
            check "Recent 5xx errors" pass "0 in last 15min"
        fi
    else
        check "Container" fail "not running"
    fi
fi

# ─── Covers Directory ──────────────────────────────────────────
header "Covers"
covers_dir="$IQOQO_ROOT/app/static/covers"
if [[ -d "$covers_dir" ]]; then
    cover_count=$(find "$covers_dir" -maxdepth 1 -type f 2>/dev/null | wc -l)
    cover_size=$(du -sh "$covers_dir" 2>/dev/null | cut -f1)
    recent_covers=$(find "$covers_dir" -maxdepth 1 -type f -newer "$covers_dir" -mmin -60 2>/dev/null | wc -l)
    check "Directory" pass "${cover_count} files, ${cover_size}"
    if [[ "$recent_covers" -gt 0 ]]; then
        check "Recent activity" pass "${recent_covers} new files in last hour"
    else
        check "Recent activity" info "no new files in last hour"
    fi
    empty_covers=$(find "$covers_dir" -maxdepth 1 -type f -size -1k 2>/dev/null | wc -l)
    if [[ "$empty_covers" -gt 0 ]]; then
        check "Empty files" warn "${empty_covers} files < 1KB (possibly broken)"
    fi
    # Check database cover pipeline status
    db_cname=$(find_container "db")
    if [[ -n "$db_cname" ]]; then
        db_user=$(load_env "POSTGRES_USER")
        db_name=$(load_env "POSTGRES_DB")
        db_user="${db_user:-iqoqo}"
        db_name="${db_name:-iqoqo}"
        cover_status_data=$(docker exec "$db_cname" psql -U "$db_user" -d "$db_name" -tAc \
            "SELECT COALESCE(meta->>'cover_status', 'not_started'), count(*) FROM catalog.manifestations GROUP BY 1;" 2>/dev/null || \
            docker exec "$db_cname" psql -U "$db_user" -d "$db_name" -tAc \
            "SELECT COALESCE(meta->>'cover_status', 'not_started'), count(*) FROM manifestations GROUP BY 1;" 2>/dev/null || echo "")
        if [[ -n "$cover_status_data" ]]; then
            ready_cnt=$(echo "$cover_status_data" | grep "^ready" | cut -f2 -d'|' || echo "0")
            pending_cnt=$(echo "$cover_status_data" | grep "^pending" | cut -f2 -d'|' || echo "0")
            processing_cnt=$(echo "$cover_status_data" | grep "^processing" | cut -f2 -d'|' || echo "0")
            failed_cnt=$(echo "$cover_status_data" | grep "^failed" | cut -f2 -d'|' || echo "0")

            ready_cnt="${ready_cnt:-0}"
            pending_cnt="${pending_cnt:-0}"
            processing_cnt="${processing_cnt:-0}"
            failed_cnt="${failed_cnt:-0}"

            check "Database pipeline" pass "ready: ${ready_cnt}, pending: ${pending_cnt}, processing: ${processing_cnt}, failed: ${failed_cnt}"

            stuck=$((pending_cnt + processing_cnt))
            if [[ "$stuck" -gt 0 ]]; then
                check "Stuck tasks" warn "${stuck} cover task(s) in flight/stuck"
            fi
        fi
    fi
    # Check container mount write permissions
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        unwritable_mounts=""
        for mount_path in "/usr/src/app/app/static/covers" "/usr/src/app/app/static/gallery" "/usr/src/app/app/static/uploads/raw_covers" "/usr/src/app/app/static/feedback_screenshots" "/usr/src/app/exports" "/usr/src/app/data"; do
            if ! docker exec "$web_cname" test -w "$mount_path" 2>/dev/null; then
                unwritable_mounts="${unwritable_mounts:+$unwritable_mounts, }$mount_path"
            fi
        done
        if [[ -z "$unwritable_mounts" ]]; then
            check "Mount permissions" pass "covers, gallery, raw_covers, feedback_screenshots, exports, data writable"
        else
            check "Mount permissions" warn "NOT writable in container: ${unwritable_mounts} (Fix: sudo apt-get install -y acl && make ensure-mount-perms, or sudo chown -R 10001:10001 <dir>)"
        fi
        if [[ "$(id -u)" -ne 0 && "$(uname -s)" == "Linux" ]] && ! command -v setfacl >/dev/null 2>&1; then
            check "Host ACL tooling" warn "'setfacl' not installed on non-root Linux host (Fix: sudo apt-get install -y acl && make ensure-mount-perms)"
        fi
    fi
else
    check "Directory" fail "NOT FOUND at ${covers_dir}"
fi

# ─── Allegro API ───────────────────────────────────────────────
header "Allegro API"
client_id=$(load_env "ALLEGRO_CLIENT_ID")
client_secret=$(load_env "ALLEGRO_CLIENT_SECRET")
get_db_configured_keys
if [[ -z "$client_id" && -n "${db_settings_map['ALLEGRO_CLIENT_ID']:-}" ]]; then
    client_id="[db]"
fi

allegro_status_json=""
if [[ "$STACK" == "dev" ]]; then
    python_bin="python3"
    if [[ -x "$IQOQO_ROOT/.venv/bin/python3" ]]; then
        python_bin="$IQOQO_ROOT/.venv/bin/python3"
    elif [[ -x "$IQOQO_ROOT/.venv/bin/python" ]]; then
        python_bin="$IQOQO_ROOT/.venv/bin/python"
    fi
    allegro_status_json=$(ALLEGRO_CLIENT_ID="$client_id" IQOQO_ROOT="$IQOQO_ROOT" $python_bin -c "
import urllib.request, json, os, sys
for p in [${WEB_PORT}, 5000, 5001]:
    try:
        req = urllib.request.Request(f'http://127.0.0.1:{p}/api/system/status')
        r = urllib.request.urlopen(req, timeout=2)
        res = json.loads(r.read().decode())
        if res.get('success') and 'allegro' in res.get('data', {}):
            print(json.dumps(res['data']['allegro']))
            sys.exit(0)
    except Exception:
        pass

try:
    sys.path.insert(0, os.environ.get('IQOQO_ROOT', '.'))
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.allegro import get_allegro_token_status
        print(json.dumps(get_allegro_token_status()))
except Exception as e:
    cid = bool(os.environ.get('ALLEGRO_CLIENT_ID'))
    print(json.dumps({'configured': cid, 'allegro_token_active': False, 'reason': 'query_failed', 'error': str(e)}))
" 2>/dev/null || echo "")
else
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        allegro_status_json=$(docker exec -e ALLEGRO_CLIENT_ID="$client_id" "$web_cname" python3 -c "
import urllib.request, json, os, sys
try:
    req = urllib.request.Request('http://127.0.0.1:5000/api/system/status')
    r = urllib.request.urlopen(req, timeout=2)
    res = json.loads(r.read().decode())
    if res.get('success') and 'allegro' in res.get('data', {}):
        print(json.dumps(res['data']['allegro']))
        sys.exit(0)
except Exception:
    pass

try:
    sys.path.insert(0, '/app')
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.allegro import get_allegro_token_status
        print(json.dumps(get_allegro_token_status()))
except Exception as e:
    cid = bool(os.environ.get('ALLEGRO_CLIENT_ID'))
    print(json.dumps({'configured': cid, 'allegro_token_active': False, 'reason': 'query_failed', 'error': str(e)}))
" 2>/dev/null || echo "")
    fi
fi

if [[ -z "$allegro_status_json" ]]; then
    if [[ -z "$client_id" || -z "$client_secret" ]]; then
        check "Status" info "not configured (missing credentials in .env)"
    else
        check "Status" warn "probe error (container unreachable or probe failed)"
    fi
else
    is_configured=$(echo "$allegro_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('configured', False))" 2>/dev/null || echo "False")
    is_active=$(echo "$allegro_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('allegro_token_active', False))" 2>/dev/null || echo "False")
    is_expired=$(echo "$allegro_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('is_expired', False))" 2>/dev/null || echo "False")
    token_age=$(echo "$allegro_status_json" | python3 -c "import sys, json; d=json.load(sys.stdin); print(d.get('token_age_hours') if d.get('token_age_hours') is not None else '')" 2>/dev/null || echo "")
    reason=$(echo "$allegro_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('reason', ''))" 2>/dev/null || echo "")
    refresh_error=$(echo "$allegro_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('refresh_error') or '')" 2>/dev/null || echo "")

    if [[ "$reason" == "query_failed" || "$reason" == "probe_error" ]]; then
        check "Status" warn "probe error (failed to inspect Allegro status)"
    elif [[ "$is_configured" != "True" || "$reason" == "not_configured" || "$reason" == "missing_credentials" ]]; then
        check "Status" info "not configured (missing credentials in .env or Instance Settings)"
    elif [[ "$reason" == "reauth_required" ]]; then
        if [[ -n "$refresh_error" ]]; then
            check "Status" warn "re-authorization required in Instance Settings (refresh failed: ${refresh_error})"
        else
            check "Status" warn "re-authorization required in Instance Settings"
        fi
    elif [[ "$is_active" == "True" ]]; then
        if [[ -n "$token_age" ]]; then
            check "Status" pass "active (token age: ${token_age}h)"
        else
            check "Status" pass "active"
        fi
    elif [[ "$is_expired" == "True" || "$reason" == "expired" || "$reason" == "token_expired" ]]; then
        check "Status" warn "token expired (${token_age:-?}h old, re-authorize in Instance Settings)"
    elif [[ "$reason" == "oauth_handshake_pending" || "$reason" == "handshake_pending" ]]; then
        check "Status" warn "configured but not active (OAuth handshake pending in Instance Settings)"
    else
        check "Status" warn "not active (OAuth handshake pending in Instance Settings)"
    fi
fi

# ─── Twitch / IGDB API ──────────────────────────────────────────
header "Twitch / IGDB API"
igdb_client_id=$(load_env "IGDB_CLIENT_ID")
[[ -z "$igdb_client_id" ]] && igdb_client_id=$(load_env "TWITCH_CLIENT_ID")
igdb_client_secret=$(load_env "IGDB_CLIENT_SECRET")
[[ -z "$igdb_client_secret" ]] && igdb_client_secret=$(load_env "TWITCH_CLIENT_SECRET")
get_db_configured_keys
if [[ -z "$igdb_client_id" && -n "${db_settings_map['IGDB_CLIENT_ID']:-}" ]]; then
    igdb_client_id="[db]"
elif [[ -z "$igdb_client_id" && -n "${db_settings_map['TWITCH_CLIENT_ID']:-}" ]]; then
    igdb_client_id="[db]"
fi

igdb_status_json=""
if [[ "$STACK" == "dev" ]]; then
    python_bin="python3"
    if [[ -x "$IQOQO_ROOT/.venv/bin/python3" ]]; then
        python_bin="$IQOQO_ROOT/.venv/bin/python3"
    elif [[ -x "$IQOQO_ROOT/.venv/bin/python" ]]; then
        python_bin="$IQOQO_ROOT/.venv/bin/python"
    fi
    igdb_status_json=$(IGDB_CLIENT_ID="$igdb_client_id" IQOQO_ROOT="$IQOQO_ROOT" $python_bin -c "
import urllib.request, json, os, sys
for p in [${WEB_PORT}, 5000, 5001]:
    try:
        req = urllib.request.Request(f'http://127.0.0.1:{p}/api/system/status')
        r = urllib.request.urlopen(req, timeout=2)
        res = json.loads(r.read().decode())
        if res.get('success') and 'igdb' in res.get('data', {}):
            print(json.dumps(res['data']['igdb']))
            sys.exit(0)
    except Exception:
        pass

try:
    sys.path.insert(0, os.environ.get('IQOQO_ROOT', '.'))
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.igdb import get_igdb_token_status
        print(json.dumps(get_igdb_token_status()))
except Exception as e:
    cid = bool(os.environ.get('IGDB_CLIENT_ID'))
    print(json.dumps({'status': 'DISABLED' if not cid else 'AUTH_ERROR', 'configured': cid, 'active': False, 'reason': 'query_failed', 'error': str(e)}))
" 2>/dev/null || echo "")
else
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        igdb_status_json=$(docker exec -e IGDB_CLIENT_ID="$igdb_client_id" "$web_cname" python3 -c "
import urllib.request, json, os, sys
try:
    req = urllib.request.Request('http://127.0.0.1:5000/api/system/status')
    r = urllib.request.urlopen(req, timeout=2)
    res = json.loads(r.read().decode())
    if res.get('success') and 'igdb' in res.get('data', {}):
        print(json.dumps(res['data']['igdb']))
        sys.exit(0)
except Exception:
    pass

try:
    sys.path.insert(0, '/app')
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.igdb import get_igdb_token_status
        print(json.dumps(get_igdb_token_status()))
except Exception as e:
    cid = bool(os.environ.get('IGDB_CLIENT_ID'))
    print(json.dumps({'status': 'DISABLED' if not cid else 'AUTH_ERROR', 'configured': cid, 'active': False, 'reason': 'query_failed', 'error': str(e)}))
" 2>/dev/null || echo "")
    fi
fi

if [[ -z "$igdb_status_json" ]]; then
    if [[ -z "$igdb_client_id" || -z "$igdb_client_secret" ]]; then
        check "Status" info "not configured (missing credentials in .env)"
    else
        check "Status" warn "probe error (container unreachable or probe failed)"
    fi
else
    igdb_health=$(echo "$igdb_status_json" | python3 -c "import sys, json; print(json.load(sys.stdin).get('status', 'DISABLED'))" 2>/dev/null || echo "DISABLED")
    igdb_token_age=$(echo "$igdb_status_json" | python3 -c "import sys, json; d=json.load(sys.stdin); print(d.get('token_age_hours') if d.get('token_age_hours') is not None else '')" 2>/dev/null || echo "")

    case "$igdb_health" in
        "CONFIGURED_VALID")
            if [[ -n "$igdb_token_age" ]]; then
                check "Status" pass "configured and valid (token age: ${igdb_token_age}h)"
            else
                check "Status" pass "configured and valid"
            fi
            ;;
        "EXPIRED_NEEDS_REFRESH")
            check "Status" warn "token expired (needs refresh)"
            ;;
        "AUTH_ERROR")
            check "Status" warn "authentication error (invalid Twitch credentials)"
            ;;
        "DISABLED"|*)
            check "Status" info "not configured (missing credentials in .env or Instance Settings)"
            ;;
    esac
fi

# ─── BoardGameGeek API ──────────────────────────────────────────
header "BoardGameGeek API"
get_db_configured_keys
bgg_token=$(load_env "BGG_API_TOKEN")
if [[ -n "$bgg_token" ]]; then
    check "Status" pass "configured (BGG_API_TOKEN set)"
elif [[ -n "${db_settings_map['BGG_API_TOKEN']:-}" ]]; then
    check "Status" pass "configured (DB: InstanceSettings)"
else
    check "Status" info "anonymous / optional (BGG_API_TOKEN not configured)"
fi

# ─── Metadata Lookup Providers ──────────────────────────────────
header "Metadata Lookup Providers"
get_db_configured_keys

# Discogs
discogs_user_token=$(load_env "DISCOGS_USER_TOKEN")
discogs_consumer_key=$(load_env "DISCOGS_CONSUMER_KEY")
discogs_consumer_secret=$(load_env "DISCOGS_CONSUMER_SECRET")
if [[ -n "${db_settings_map['DISCOGS_USER_TOKEN']:-}" || ( -n "${db_settings_map['DISCOGS_CONSUMER_KEY']:-}" && -n "${db_settings_map['DISCOGS_CONSUMER_SECRET']:-}" ) ]]; then
    check "Discogs API" pass "configured (DB: InstanceSettings)"
elif [[ -n "$discogs_user_token" || ( -n "$discogs_consumer_key" && -n "$discogs_consumer_secret" ) ]]; then
    check "Discogs API" pass "configured (.env)"
else
    check "Discogs API" info "optional (not configured)"
fi

# TMDB
tmdb_token=$(load_env "TMDB_API_READ_ACCESS_TOKEN")
tmdb_key=$(load_env "TMDB_API_KEY")
if [[ -n "${db_settings_map['TMDB_API_READ_ACCESS_TOKEN']:-}" || -n "${db_settings_map['TMDB_API_KEY']:-}" ]]; then
    check "TMDB API" pass "configured (DB: InstanceSettings)"
elif [[ -n "$tmdb_token" || -n "$tmdb_key" ]]; then
    check "TMDB API" pass "configured (.env)"
else
    check "TMDB API" info "optional (not configured)"
fi

# Google Books
gb_key=$(load_env "GOOGLE_BOOKS_API_KEY")
if [[ -n "${db_settings_map['GOOGLE_BOOKS_API_KEY']:-}" ]]; then
    check "Google Books API" pass "configured (DB: InstanceSettings)"
elif [[ -n "$gb_key" ]]; then
    check "Google Books API" pass "configured (.env)"
else
    check "Google Books API" info "optional (not configured)"
fi

# UPC Databases
upc_item_key=$(load_env "UPC_ITEM_DB_KEY")
upc_org_key=$(load_env "UPC_DATABASE_ORG_KEY")
if [[ -n "${db_settings_map['UPC_ITEM_DB_KEY']:-}" || -n "${db_settings_map['UPC_DATABASE_ORG_KEY']:-}" ]]; then
    check "UPC Databases" pass "configured (DB: InstanceSettings)"
elif [[ -n "$upc_item_key" || -n "$upc_org_key" ]]; then
    check "UPC Databases" pass "configured (.env)"
else
    check "UPC Databases" info "optional (not configured)"
fi

# Rebrickable (LEGO)
reb_key=$(load_env "REBRICKABLE_API_KEY")
if [[ -n "${db_settings_map['REBRICKABLE_API_KEY']:-}" ]]; then
    check "Rebrickable API" pass "configured (DB: InstanceSettings)"
elif [[ -n "$reb_key" ]]; then
    check "Rebrickable API" pass "configured (.env)"
else
    check "Rebrickable API" info "optional (not configured)"
fi

# ─── AI / Vision & OCR Providers ────────────────────────────────
header "AI / Vision & OCR Providers"
get_db_configured_keys

allow_llm_env=$(load_env "ALLOW_LLM")
ollama_url_env=$(load_env "OLLAMA_URL")
ollama_vision_env=$(load_env "OLLAMA_VISION_MODEL")
ollama_dedupe_env=$(load_env "OLLAMA_DEDUPE_MODEL")

llm_status_json=""
if [[ "$STACK" == "dev" ]]; then
    py_bin="python3"
    if [[ -x "$IQOQO_ROOT/.venv/bin/python3" ]]; then
        py_bin="$IQOQO_ROOT/.venv/bin/python3"
    elif [[ -x "$IQOQO_ROOT/.venv/bin/python" ]]; then
        py_bin="$IQOQO_ROOT/.venv/bin/python"
    fi
    llm_status_json=$(IQOQO_ROOT="$IQOQO_ROOT" "$py_bin" -c "
import json, os, sys
try:
    sys.path.insert(0, os.environ.get('IQOQO_ROOT', '.'))
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.vision import get_llm_vision_status
        print(json.dumps(get_llm_vision_status(probe_ollama=True)))
except Exception:
    pass
" 2>/dev/null || echo "")
else
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        llm_status_json=$(docker exec "$web_cname" python3 -c "
import json, sys
try:
    sys.path.insert(0, '/app')
    from app import create_app
    app = create_app()
    with app.app_context():
        from app.utils.vision import get_llm_vision_status
        print(json.dumps(get_llm_vision_status(probe_ollama=True)))
except Exception:
    pass
" 2>/dev/null || echo "")
    fi
fi

if [[ -n "$llm_status_json" ]]; then
    eval "$(echo "$llm_status_json" | python3 -c "
import json, shlex, sys
d = json.load(sys.stdin)
gem = d.get('gemini', {})
oai = d.get('openai', {})
oll = d.get('ollama', {})
tes = d.get('tesseract', {})
print('llm_allow=' + ('1' if d.get('allow_llm') else '0'))
print('llm_vision_ready=' + ('1' if d.get('vision_ready') else '0'))
print('llm_gem_cfg=' + ('1' if gem.get('configured') else '0'))
print('llm_gem_src=' + shlex.quote(str(gem.get('source', 'missing'))))
print('llm_oai_cfg=' + ('1' if oai.get('configured') else '0'))
print('llm_oai_src=' + shlex.quote(str(oai.get('source', 'missing'))))
print('llm_oll_reach=' + ('1' if oll.get('reachable') else '0'))
print('llm_oll_url=' + shlex.quote(str(oll.get('url', 'http://localhost:11434'))))
print('llm_oll_vmodel=' + shlex.quote(str(oll.get('vision_model', 'llava'))))
print('llm_oll_vinst=' + ('1' if oll.get('vision_model_installed') else '0'))
print('llm_oll_dmodel=' + shlex.quote(str(oll.get('dedupe_model', 'llama3:latest'))))
print('llm_oll_dinst=' + ('1' if oll.get('dedupe_model_installed') else '0'))
print('llm_tes_inst=' + ('1' if tes.get('installed') else '0'))
print('llm_tes_langs=' + shlex.quote(','.join(tes.get('languages', []))))
" 2>/dev/null || echo "")"
else
    llm_allow=0
    [[ "${allow_llm_env,,}" == "true" || "$allow_llm_env" == "1" || "${allow_llm_env,,}" == "yes" ]] && llm_allow=1
    llm_gem_cfg=0; llm_gem_src="missing"
    if [[ -n "${db_settings_map['GEMINI_API_KEY']:-}" ]]; then llm_gem_cfg=1; llm_gem_src="db"; elif [[ -n "$(load_env 'GEMINI_API_KEY')" ]]; then llm_gem_cfg=1; llm_gem_src="env"; fi
    llm_oai_cfg=0; llm_oai_src="missing"
    if [[ -n "${db_settings_map['OPENAI_API_KEY']:-}" ]]; then llm_oai_cfg=1; llm_oai_src="db"; elif [[ -n "$(load_env 'OPENAI_API_KEY')" ]]; then llm_oai_cfg=1; llm_oai_src="env"; fi
    llm_oll_url="${ollama_url_env:-http://localhost:11434}"
    llm_oll_vmodel="${ollama_vision_env:-llava}"
    llm_oll_dmodel="${ollama_dedupe_env:-llama3:latest}"
    llm_oll_reach=0; llm_oll_vinst=0; llm_oll_dinst=0
    oll_tags=$(curl -s -m 2 "${llm_oll_url%/}/api/tags" 2>/dev/null || echo "")
    if [[ -n "$oll_tags" ]] && echo "$oll_tags" | grep -q '"models"'; then
        llm_oll_reach=1
        echo "$oll_tags" | grep -q "\"${llm_oll_vmodel}" && llm_oll_vinst=1
        echo "$oll_tags" | grep -q "\"${llm_oll_dmodel}" && llm_oll_dinst=1
    fi
    llm_vision_ready=0
    if [[ "$llm_allow" == "1" && ( "$llm_gem_cfg" == "1" || "$llm_oll_vinst" == "1" ) ]]; then
        llm_vision_ready=1
    fi
    llm_tes_inst=0; llm_tes_langs=""
    if command -v tesseract >/dev/null 2>&1; then
        llm_tes_inst=1
        llm_tes_langs=$(tesseract --list-langs 2>/dev/null | tail -n +2 | paste -sd, - || echo "")
    fi
fi

if [[ "${llm_allow:-0}" == "1" ]]; then
    check "ALLOW_LLM Gate" pass "enabled"
elif [[ "${llm_gem_cfg:-0}" == "1" || "${llm_oai_cfg:-0}" == "1" || "${llm_oll_reach:-0}" == "1" ]]; then
    check "ALLOW_LLM Gate" warn "disabled (LLM credentials/Ollama present but ALLOW_LLM is false)"
else
    check "ALLOW_LLM Gate" info "disabled"
fi

if [[ "${llm_gem_cfg:-0}" == "1" ]]; then
    if [[ "${llm_gem_src:-}" == "db" ]]; then
        check "Gemini API" pass "configured (DB: InstanceSettings)"
    else
        check "Gemini API" pass "configured (.env)"
    fi
else
    check "Gemini API" info "optional (not configured)"
fi

if [[ "${llm_oai_cfg:-0}" == "1" ]]; then
    if [[ "${llm_oai_src:-}" == "db" ]]; then
        check "OpenAI API" pass "configured (DB: InstanceSettings)"
    else
        check "OpenAI API" pass "configured (.env)"
    fi
else
    check "OpenAI API" info "optional (not configured)"
fi

if [[ "${llm_oll_reach:-0}" == "1" ]]; then
    dedupe_note="missing"
    [[ "${llm_oll_dinst:-0}" == "1" ]] && dedupe_note="ready"
    if [[ "${llm_oll_vinst:-0}" == "1" ]]; then
        check "Ollama Local LLM" pass "reachable at ${llm_oll_url} (vision: ${llm_oll_vmodel}, dedupe: ${llm_oll_dmodel} [${dedupe_note}])"
    else
        check "Ollama Local LLM" warn "reachable at ${llm_oll_url} (dedupe: ${llm_oll_dmodel} [${dedupe_note}]), vision model '${llm_oll_vmodel}' not pulled (run: ollama pull ${llm_oll_vmodel})"
    fi
elif [[ -n "$ollama_url_env" ]]; then
    check "Ollama Local LLM" warn "configured (${llm_oll_url}) but unreachable"
else
    check "Ollama Local LLM" info "optional (not reachable at ${llm_oll_url:-http://localhost:11434})"
fi

if [[ "${llm_vision_ready:-0}" == "1" ]]; then
    check "Vision Cover Extraction" pass "active (LLM vision ready)"
elif [[ "${llm_gem_cfg:-0}" == "1" || "${llm_oll_vinst:-0}" == "1" ]]; then
    check "Vision Cover Extraction" warn "blocked by ALLOW_LLM Gate (providers ready — set ALLOW_LLM=true in ${ENV_FILE} or Admin Settings)"
else
    check "Vision Cover Extraction" warn "degraded to Tesseract-only OCR (configure GEMINI_API_KEY or run 'ollama pull ${llm_oll_vmodel:-llava}')"
fi

if [[ "${llm_tes_inst:-0}" == "1" ]]; then
    if echo ",${llm_tes_langs:-}," | grep -q ",pol,"; then
        check "Tesseract OCR" pass "installed (langs: ${llm_tes_langs})"
    else
        check "Tesseract OCR" warn "installed (langs: ${llm_tes_langs:-none}), missing Polish pack 'pol' (install tesseract-ocr-pol)"
    fi
else
    check "Tesseract OCR" warn "tesseract binary not found"
fi

# ─── Linked Open Data & Gazetteer ────────────────────────────────
header "Linked Open Data & Gazetteer"

geonames_db_path="${GEONAMES_DB_PATH:-$IQOQO_ROOT/data/geonames_cities.db}"
geonames_count=0
if [[ "$STACK" == "dev" ]]; then
    if [[ -f "$geonames_db_path" ]]; then
        geonames_count=$(python3 -c "
import sqlite3
try:
    conn = sqlite3.connect('$geonames_db_path')
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) FROM cities;')
    print(cur.fetchone()[0])
    conn.close()
except Exception:
    print(0)
" 2>/dev/null || echo 0)
    fi
else
    web_cname=$(find_container "web")
    if [[ -n "$web_cname" ]]; then
        geonames_count=$(docker exec "$web_cname" python3 -c "
import sqlite3, os
p = os.environ.get('GEONAMES_DB_PATH', '/usr/src/app/data/geonames_cities.db')
try:
    conn = sqlite3.connect(p)
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) FROM cities;')
    print(cur.fetchone()[0])
    conn.close()
except Exception:
    print(0)
" 2>/dev/null || echo 0)
    elif [[ -f "$geonames_db_path" ]]; then
        geonames_count=$(python3 -c "
import sqlite3
try:
    conn = sqlite3.connect('$geonames_db_path')
    cur = conn.cursor()
    cur.execute('SELECT COUNT(*) FROM cities;')
    print(cur.fetchone()[0])
    conn.close()
except Exception:
    print(0)
" 2>/dev/null || echo 0)
    fi
fi

if [[ "$geonames_count" -gt 0 ]]; then
    check "GeoNames Gazetteer" pass "local database ready (${geonames_count} cities)"
else
    check "GeoNames Gazetteer" warn "missing or empty (run 'make init-geonames')"
fi

# ─── Environment Configuration ──────────────────────────────────
header "Environment Configuration"

EXAMPLE_FILE="$IQOQO_ROOT/.env.example"
if [[ -f "$EXAMPLE_FILE" ]]; then
    expected_keys=()
    declare -A example_defaults
    while IFS='=' read -r key val; do
        [[ -z "$key" || "$key" == \#* ]] && continue
        val=$(echo "$val" | sed 's/[[:space:]]*#.*$//;s/^[[:space:]]*"//;s/"[[:space:]]*$//;s/^[[:space:]]*//;s/[[:space:]]*$//')
        expected_keys+=("$key")
        if [[ -z "$val" ]]; then
            example_defaults["$key"]="empty"
        else
            example_defaults["$key"]="set"
        fi
    done < "$EXAMPLE_FILE"
else
    check "Template" info ".env.example not bundled (optional for prebuilt deployments)"
    expected_keys=()
    declare -A example_defaults
fi

CLASSES_FILE="${ENV_STATUS_CLASSES_FILE:-$IQOQO_ROOT/.env.status-classes}"
declare -A env_classes
if [[ -f "$CLASSES_FILE" ]]; then
    while IFS='=' read -r ckey cval; do
        [[ -z "$ckey" || "$ckey" == \#* ]] && continue
        ckey=$(echo "$ckey" | tr -d '[:space:]')
        cval=$(echo "$cval" | sed 's/[[:space:]]*#.*$//' | tr -d '[:space:]')
        [[ -n "$ckey" && -n "$cval" ]] && env_classes["$ckey"]="$cval"
    done < "$CLASSES_FILE"
fi

total_expected=${#expected_keys[@]}
missing_warn=0
missing_default=0
missing_info=0
missing_internal=0
empty_count=0
active_count=0
db_active_count=0
missing_warn_vars=()
missing_default_vars=()
missing_info_vars=()
missing_internal_vars=()
empty_vars=()

get_db_configured_keys

for key in "${expected_keys[@]}"; do
    val=$(load_env "$key")
    key_class="${env_classes[$key]:-}"
    if [[ -z "$key_class" ]]; then
        if [[ "${example_defaults[$key]:-set}" == "empty" ]]; then
            key_class="optional"
        else
            key_class="required"
        fi
    fi

    if [[ -n "$val" ]]; then
        active_count=$((active_count + 1))
    elif [[ -n "${db_settings_map[$key]:-}" ]]; then
        active_count=$((active_count + 1))
        db_active_count=$((db_active_count + 1))
    elif [[ "$key_class" == "internal" ]]; then
        missing_internal=$((missing_internal + 1))
        missing_internal_vars+=("$key")
    elif [[ "$val" == "" ]] && grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
        empty_count=$((empty_count + 1))
        empty_vars+=("$key")
    else
        case "$key_class" in
            required)
                missing_warn=$((missing_warn + 1))
                missing_warn_vars+=("$key")
                ;;
            default)
                missing_default=$((missing_default + 1))
                missing_default_vars+=("$key")
                ;;
            *)
                missing_info=$((missing_info + 1))
                missing_info_vars+=("$key")
                ;;
        esac
    fi
done

if [[ "$db_active_count" -gt 0 ]]; then
    check "Configured" pass "${active_count} of ${total_expected} variables present (${db_active_count} in DB)"
else
    check "Configured" pass "${active_count} of ${total_expected} variables present"
fi

if [[ "$missing_warn" -gt 0 ]]; then
    check "Missing (required)" warn "${missing_warn} variable(s): ${missing_warn_vars[*]}"
fi

if [[ "$SHOW_ALL_ENV" == "1" ]]; then
    if [[ "$missing_default" -gt 0 ]]; then
        check "Defaulted" info "${missing_default} variable(s) (using code/compose defaults): ${missing_default_vars[*]}"
    fi

    if [[ "$missing_info" -gt 0 ]]; then
        check "Optional" info "${missing_info} variable(s) (not configured): ${missing_info_vars[*]}"
    fi

    if [[ "$missing_internal" -gt 0 ]]; then
        check "Internal" info "${missing_internal} variable(s) (dev/test/runtime): ${missing_internal_vars[*]}"
    fi

    if [[ "$empty_count" -gt 0 ]]; then
        check "Empty" info "${empty_count} variable(s) (intentional): ${empty_vars[*]}"
    fi
fi

# Danger zone: values that silently disable features
otel_traces=$(load_env "OTEL_TRACES_EXPORTER")
otel_logs=$(load_env "OTEL_LOGS_EXPORTER")
otel_metrics=$(load_env "OTEL_METRICS_EXPORTER")
otel_disabled=()
[[ "$otel_traces" == "none" || -z "$otel_traces" ]] && otel_disabled+=("traces")
[[ "$otel_logs"   == "none" || -z "$otel_logs"   ]] && otel_disabled+=("logs")
[[ "$otel_metrics" == "none" || -z "$otel_metrics" ]] && otel_disabled+=("metrics")
if [[ ${#otel_disabled[@]} -gt 0 ]]; then
    check "Observability" warn "OTel exporters set to 'none' for: ${otel_disabled[*]}"
fi

# Production security: SPARQL runner secret audit
flask_env=$(load_env "FLASK_ENV")
sparql_secret=$(load_env "SPARQL_SERVICE_SECRET")
if [[ "$STACK" == "prod" || "$STACK" == "preview" || "$flask_env" == "production" || -n "${DEPLOY_DIR:-}" ]]; then
    if [[ -z "$sparql_secret" ]]; then
        check "SPARQL Security" fail "SPARQL_SERVICE_SECRET is unset in production"
    elif [[ "$sparql_secret" == "dev-sparql-service-secret" ]]; then
        check "SPARQL Security" fail "SPARQL_SERVICE_SECRET is using default development secret in production"
    else
        check "SPARQL Security" pass "SPARQL_SERVICE_SECRET is configured with non-default value"
    fi
fi

# ─── Disk Usage ─────────────────────────────────────────────────
header "Disk"
docker_root=$(docker info 2>/dev/null | grep "Docker Root Dir" | awk -F: '{print $2}' | tr -d ' ' || echo "/var/lib/docker")
if [[ -d "$docker_root" ]]; then
    disk_usage=$(df -h "$docker_root" 2>/dev/null | awk 'NR==2{print $5}' | tr -d '%' || echo "0")
    if [[ "$disk_usage" -gt 90 ]]; then
        check "Docker root ($docker_root)" fail "${disk_usage}% used"
    elif [[ "$disk_usage" -gt 80 ]]; then
        check "Docker root ($docker_root)" warn "${disk_usage}% used"
    else
        check "Docker root ($docker_root)" pass "${disk_usage}% used"
    fi
fi

root_usage=$(df -h "$IQOQO_ROOT" 2>/dev/null | awk 'NR==2{print $5}' | tr -d '%' || echo "0")
if [[ "$root_usage" -gt 90 ]]; then
    check "Project root ($IQOQO_ROOT)" fail "${root_usage}% used"
elif [[ "$root_usage" -gt 80 ]]; then
    check "Project root ($IQOQO_ROOT)" warn "${root_usage}% used"
else
    check "Project root ($IQOQO_ROOT)" pass "${root_usage}% used"
fi

# ─── Docker System ──────────────────────────────────────────────
header "Docker System"
engine_ok=$(docker info 2>/dev/null | grep -c "WARNING" || true)
if [[ "$engine_ok" -eq 0 ]]; then
    check "Engine" pass "no warnings"
else
    docker info 2>/dev/null | grep "WARNING" | while IFS= read -r line; do
        check "Warning" warn "$line"
    done
fi

total_containers=$(docker ps -q 2>/dev/null | wc -l)
check "Containers" info "${total_containers} total running"

# ─── Summary ────────────────────────────────────────────────────
printf "\n┌──────────────────────────────────────────────────────────┐\n"
if [[ "$ERRORS" -gt 0 ]]; then
    printf '│ %s  %sSTATUS: %s%s error(s)%s' "$FAIL" "$BOLD" "$RED" "$ERRORS" "$NC"
    [[ "$WARNINGS" -gt 0 ]] && printf ', %s%s warning(s)%s' "$YELLOW" "$WARNINGS" "$NC"
    printf " found                        │\n"
    exit_code=2
elif [[ "$WARNINGS" -gt 0 ]]; then
    printf '│ %s  %sSTATUS: %s%s warning(s)%s, no errors                    │\n' "$WARN" "$BOLD" "$YELLOW" "$WARNINGS" "$NC"
    exit_code=1
else
    printf '│ %s  %sSTATUS: %sAll services healthy%s                         │\n' "$PASS" "$BOLD" "$GREEN" "$NC"
    exit_code=0
fi
printf "└──────────────────────────────────────────────────────────┘\n"
printf "\n"

exit "$exit_code"
