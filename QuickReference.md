# Quick Reference — OpenProject MCP Server

> Committed project quickstart notes. Contains NO secrets. Never paste API
> keys, tokens, or passwords here; use `$API_KEY`/env vars.

## Durable Facts
| Item | Value |
|------|-------|
| MCP port | `MCP_SERVER_PORT` (e.g. 6893) |
| Internal base URL | `OPENPROJECT_BASE_URL` (e.g. `http://mcpdev-openproject-sel6-web:8080`) |
| Public URL | `OPENPROJECT_PUBLIC_URL` (e.g. `http://openproject.example.test`; defaults to `OPENPROJECT_BASE_URL` when unset) |
| Auth scheme | Inbound `Authorization: Bearer <api-token>`; client forwards `Basic base64("apikey:<api-token>")` to OpenProject REST API v3 |
| API quirks | OpenProject API v3 requires `lockVersion` for many updates; meetings take `startTime` + `duration` (the MCP tool accepts `start_time`/`end_time` and converts); recurring meetings require a future start and camelCase API fields; delete endpoints return 404 on repeat except `remove_work_package_watcher` (repeat no-ops); project deletion is async and retried if a project remains `active=false`; no SMTP in dev stack logs harmless mail-job retries;  time-entry/meeting dates are date-only (`YYYY-MM-DD`) or ISO 8601 with offset for datetimes; list endpoints require `pageSize`/`offset` and `list_non_working_days` needs a date filter to return records |
| Key API paths | `/api/v3/work_packages`, `/api/v3/projects`, `/api/v3/versions`, `/api/v3/memberships`, `/api/v3/users`, `/api/v3/groups`, `/api/v3/meetings`, `/api/v3/recurring_meetings`, `/api/v3/time_entries`, `/api/v3/news`, `/api/v3/grids`, `/api/v3/reminders`, `/api/v3/documents`, `/api/v3/days/*`, `/api/v3/attachments` |
| Smoke / audit commands | see below |

## Disposable Dev Stack (dind — §3M)
```bash
export DOCKER_HOST="${DOCKER_HOST:?point at the dind daemon}"   # e.g. tcp://paperclip-docker:2375
TASK_ID="<short-id>"
NET="mcpdev-openproject-${TASK_ID}"
docker network create --label "mcpdev.task=${TASK_ID}" "$NET"  # once per task
# Backend image/compose source (official OpenProject compose stable/18):
#   openproject/openproject:18-slim (18.0.3)
#   openproject/postgres:18
#   memcached:1.6-alpine
#   curlimages/curl:8.11.0 (helper)
# Required services: db (Postgres 18, volume at /var/lib/postgresql), cache (memcached),
#   seeder (one-shot migrate+seed), web, worker; cron optional.
# Bootstrap (procedure only; generate DB_PASSWORD and SECRET_KEY_BASE at runtime):
#   1) run seeder: openproject/openproject:18-slim ./docker/prod/seeder with
#      OPENPROJECT_HTTPS=false, OPENPROJECT_HSTS=false, OPENPROJECT_HOST__NAME=<web-container>:8080,
#      OPENPROJECT_RAILS__CACHE__STORE=memcache,
#      OPENPROJECT_CACHE__MEMCACHE__SERVER=<cache-container>:11211,
#      DATABASE_URL=postgres://postgres:<DB_PASSWORD>@<db-container>/openproject?pool=20&encoding=unicode&reconnect=true,
#      SECRET_KEY_BASE=<generated>, volume <task>-opdata:/var/openproject/assets
#   2) start web (./docker/prod/web) and worker (./docker/prod/worker) with the same env;
#      readiness: curl http://localhost:8080/health_checks/default inside web (HTTP 200)
#   3) mint dev API token and seed dev fixtures in one rails runner call (web container):
#      Setting.users_deletable_by_admins = true;
#      admin=User.find_by(login:'admin'); project=Project.find_by(identifier:'demo-project');
#      CostType.find_or_create_by!(name:'Dev Cost'){|c| c.unit='hours'; c.unit_plural='hours'};
#      Budget.find_or_create_by!(project:project,subject:'Dev Budget'){|b| b.author=admin; b.description=''; b.fixed_date=Date.new(2026,12,31); b.base_amount=0};
#      Document.find_or_create_by!(project:project,title:'Dev Document'){|d| d.description='Seed document for dev stack'};
#      NonWorkingDay.find_or_create_by!(date:Date.new(2026,12,31)){|n| n.name='Dev Holiday'};
#      puts Token::API.create!(user: admin).plain_value  # last stdout line -> $API_KEY
# Generated values go ONLY to /tmp/mcpdev/${TASK_ID}/sandbox.env (chmod 600);
# never commit them. Pass DB/API values by task-network container names.
```

## Build & Run MCP Server (task network)
```bash
docker build --label "mcpdev.task=${TASK_ID}" -t openproject-mcp .
MCP_CONTAINER="mcpdev-openproject-${TASK_ID}-mcp"
docker rm -f "$MCP_CONTAINER" 2>/dev/null
docker run -d --name "$MCP_CONTAINER" --network "$NET" \
    --label "mcpdev.task=${TASK_ID}" \
    -e OPENPROJECT_BASE_URL="http://mcpdev-openproject-${TASK_ID}-web:8080" \
    -e OPENPROJECT_PUBLIC_URL="http://openproject.example.test" \
    -e MCP_SERVER_PORT=6893 \
    openproject-mcp
```

## Run Tests and Semantic Audit
```bash
docker exec "$MCP_CONTAINER" \
    env API_KEY="$API_KEY" MCP_URL="http://${MCP_CONTAINER}:6893/mcp" \
    OPENPROJECT_BASE_URL="$OPENPROJECT_BASE_URL" \
    OPENPROJECT_PUBLIC_URL="$OPENPROJECT_PUBLIC_URL" \
    python -m src.test_runner
docker exec "$MCP_CONTAINER" \
    env API_KEY="$API_KEY" MCP_URL="http://${MCP_CONTAINER}:6893/mcp" \
    OPENPROJECT_BASE_URL="$OPENPROJECT_BASE_URL" \
    OPENPROJECT_PUBLIC_URL="$OPENPROJECT_PUBLIC_URL" \
    python -m src.audit.runner --all \
      --report /tmp/openproject-audit.md --json /tmp/openproject-audit.json
docker exec "$MCP_CONTAINER" python -m src.audit.runner --l0
docker exec "$MCP_CONTAINER" python -m src.audit.selftest
```

## Teardown
```bash
docker ps -aq --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker rm -f
docker network rm "$NET"
docker volume ls -q --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker volume rm
docker images -q --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker rmi 2>/dev/null || true
rm -f "/tmp/mcpdev/${TASK_ID}/sandbox.env"
```

## Files
- `src/main.py` — Tool definitions, Pydantic input models, MCP entrypoint
- `src/client.py` — OpenProject API client, projection helpers, public URL rewriting
- `src/test_runner.py` — Smoke test harness
- `src/audit/` — Semantic audit suite (`python -m src.audit.runner`)
