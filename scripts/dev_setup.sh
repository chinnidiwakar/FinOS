#!/usr/bin/env bash
# FinOS dev environment setup
# Usage: bash scripts/dev_setup.sh
#
# Supports both Colima (recommended, free) and Docker Desktop.
# Idempotent — safe to re-run after git pull.
set -euo pipefail

# ── Colours ───────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; BLUE='\033[0;34m'; NC='\033[0m'
ok()   { echo -e "${GREEN}  ✓ $*${NC}"; }
info() { echo -e "${BLUE}  → $*${NC}"; }
warn() { echo -e "${YELLOW}  ⚠ $*${NC}"; }
die()  { echo -e "${RED}  ✗ $*${NC}"; exit 1; }
step() { echo -e "\n${BLUE}▶ $*${NC}"; }

# ── 1. Homebrew ───────────────────────────────────────────────────────────────
step "Checking Homebrew"
if ! command -v brew &>/dev/null; then
    die "Homebrew not found. Install it first: https://brew.sh"
fi
ok "Homebrew $(brew --version | head -1 | awk '{print $2}')"

# ── 2. mise ───────────────────────────────────────────────────────────────────
step "Checking mise"
if ! command -v mise &>/dev/null; then
    info "Installing mise via Homebrew..."
    brew install mise
fi
ok "mise $(mise --version)"

# ── 3. Container runtime (Colima or Docker Desktop) ───────────────────────────
step "Setting up container runtime"

docker_running() { docker info &>/dev/null 2>&1; }

if docker_running; then
    ok "Docker daemon already running"

elif command -v colima &>/dev/null; then
    # Colima installed — start it if not running
    if colima status 2>/dev/null | grep -q "running"; then
        ok "Colima already running"
    else
        info "Starting Colima..."
        colima start
        ok "Colima started"
    fi

    # Verify Docker CLI + Compose are installed
    if ! command -v docker &>/dev/null; then
        info "Installing Docker CLI + Compose..."
        brew install docker docker-compose
    fi

elif command -v docker &>/dev/null; then
    # Docker CLI present but daemon not running (Docker Desktop installed but not started)
    die "Docker is installed but not running. Start Docker Desktop, then re-run this script."

else
    # Nothing installed — install Colima + Docker CLI
    info "No container runtime found. Installing Colima + Docker CLI via Homebrew..."
    brew install colima docker docker-compose
    info "Starting Colima (first start takes ~1 min to download the VM)..."
    colima start
    ok "Colima installed and started"
fi

# Sanity-check after any of the above paths
docker_running || die "Docker daemon still not reachable. Check 'colima status' or Docker Desktop."
ok "Container runtime ready  ($(docker version --format '{{.Server.Version}}' 2>/dev/null || echo 'unknown'))"

# ── Ensure 'docker compose' v2 plugin is wired up ─────────────────────────────
step "Checking Docker Compose"
if docker compose version &>/dev/null 2>&1; then
    ok "docker compose $(docker compose version --short 2>/dev/null || echo 'v2') (plugin)"
elif command -v docker-compose &>/dev/null; then
    # Standalone binary exists — symlink it as a Docker CLI plugin so
    # 'docker compose' (with space) works, which is what the Makefile uses.
    info "Wiring docker-compose as a Docker CLI plugin..."
    mkdir -p ~/.docker/cli-plugins
    COMPOSE_BIN="$(command -v docker-compose)"
    ln -sf "$COMPOSE_BIN" ~/.docker/cli-plugins/docker-compose
    ok "Linked $COMPOSE_BIN → ~/.docker/cli-plugins/docker-compose"
    docker compose version &>/dev/null 2>&1 \
        && ok "docker compose plugin ready" \
        || warn "Symlink created but plugin still not detected — may need a new shell"
else
    info "Installing docker-compose via Homebrew..."
    brew install docker-compose
    mkdir -p ~/.docker/cli-plugins
    ln -sf "$(brew --prefix)/opt/docker-compose/bin/docker-compose" \
           ~/.docker/cli-plugins/docker-compose
    ok "docker-compose installed and linked as plugin"
fi

# ── 4. mise tools (Python 3.12, Node 20) ─────────────────────────────────────
step "Installing tool versions via mise"
mise trust --quiet 2>/dev/null || true
mise install --quiet
ok "Python $(mise exec -- python --version 2>&1 | cut -d' ' -f2)  ·  Node $(mise exec -- node --version)"

# ── 5. Python venv ────────────────────────────────────────────────────────────
step "Setting up Python virtual environment"
if [ ! -d ".venv" ]; then
    info "Creating .venv..."
    mise exec -- python -m venv .venv
fi
info "Installing Python dependencies..."
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r api/requirements.txt -r parsers/requirements.txt
ok "Python dependencies ready"

# ── 6. Node deps ──────────────────────────────────────────────────────────────
step "Installing Node.js dependencies"
if [ ! -d "web/node_modules" ] || [ ! -f "web/node_modules/.package-lock.json" ]; then
    info "Running npm install in web/..."
    mise exec -- npm install --prefix web --silent
    ok "Node dependencies installed"
else
    ok "node_modules already present"
fi

# ── 7. Config files ───────────────────────────────────────────────────────────
step "Creating config files"

write_if_missing() {
    local file="$1"; local content="$2"
    if [ ! -f "$file" ]; then
        echo "$content" > "$file"
        ok "Created $file"
    else
        ok "$file already exists (not overwritten)"
    fi
}

write_if_missing ".env" \
"# Local dev — API on host, DB in Docker. Generated by dev_setup.sh.
DATABASE_URL=postgresql+asyncpg://finos:devpass@127.0.0.1:5432/finos
REDIS_URL=redis://:devpass@127.0.0.1:6379/0
SECRET_KEY=dev_only_not_for_production_placeholder_key_32ch
ENCRYPTION_KEY=dev_encryption_key_placeholder
DEBUG=true"

write_if_missing "infra/compose/.env" \
"# Docker Compose dev config. Generated by dev_setup.sh.
POSTGRES_DB=finos
POSTGRES_USER=finos
POSTGRES_PASSWORD=devpass
REDIS_PASSWORD=devpass
DATABASE_URL=postgresql+asyncpg://finos:devpass@db:5432/finos
REDIS_URL=redis://:devpass@redis:6379/0
SECRET_KEY=dev_only_not_for_production_placeholder_key_32ch
ENCRYPTION_KEY=dev_encryption_key_placeholder
DEBUG=true"

write_if_missing "web/.env.local" \
"# FastAPI URL for Next.js Server Components. Generated by dev_setup.sh.
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000"

# ── 8. Start DB + Redis ───────────────────────────────────────────────────────
step "Starting Postgres + Redis containers"
COMPOSE="docker compose -f infra/compose/docker-compose.yml"

$COMPOSE pull db redis --quiet 2>/dev/null || true
$COMPOSE up -d db redis
ok "Containers started"

# ── 9. Wait for Postgres ──────────────────────────────────────────────────────
step "Waiting for Postgres to be ready"
MAX=30; N=0
until $COMPOSE exec -T db pg_isready -U finos -d finos &>/dev/null; do
    N=$((N+1)); [ $N -ge $MAX ] && die "Postgres not ready after ${MAX}s — check: $COMPOSE logs db"
    printf "."; sleep 1
done
echo ""; ok "Postgres is ready"

# ── 10. Migrations ────────────────────────────────────────────────────────────
step "Running database migrations"
OUT=$(PYTHONPATH=. .venv/bin/alembic upgrade head 2>&1)
if echo "$OUT" | grep -q "Running upgrade"; then ok "Migrations applied"
elif echo "$OUT" | grep -q "up to date";    then ok "Already up to date"
else ok "Migrations complete"; fi

# ── 11. Seed category rules ───────────────────────────────────────────────────
step "Seeding category rules"
SEED_OUT=$(PYTHONPATH=. .venv/bin/python scripts/seed_categories.py 2>&1 | tail -1)
ok "$SEED_OUT"

# ── 12. TypeScript check ──────────────────────────────────────────────────────
step "TypeScript type-check"
if mise exec -- npm run type-check --prefix web --silent 2>&1 | grep -q "error TS"; then
    warn "TypeScript errors — run 'cd web && npm run type-check' for details"
else
    ok "TypeScript clean"
fi

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}  FinOS dev environment ready!${NC}"
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo "  Open two terminals:"
echo ""
echo -e "    ${YELLOW}make dev-api${NC}   # FastAPI  → http://127.0.0.1:8000"
echo -e "    ${YELLOW}make dev-web${NC}   # Next.js  → http://127.0.0.1:3000"
echo ""
echo "  Useful commands:"
echo "    make migrate     — re-run DB migrations after a git pull"
echo "    make shell-db    — psql into the database"
echo "    make dev-db      — restart Postgres + Redis"
echo "    colima status    — check Colima VM status"
echo ""
