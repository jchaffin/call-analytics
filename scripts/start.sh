#!/usr/bin/env zsh

# Resolve script directory and project root (works in zsh and bash)
if [ -n "$BASH_VERSION" ]; then
SCRIPT_PATH="${BASH_SOURCE[0]}"
elif [ -n "$ZSH_VERSION" ]; then
SCRIPT_PATH="${(%):-%N}"
else
SCRIPT_PATH="$0"
fi
SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
ROOT_DIR="${SCRIPT_DIR%/scripts}"

# Start script for QA Voice Agent Analytics System
# This script starts both the FastAPI backend and Next.js dashboard

echo "Starting QA Voice Agent Analytics System..."

# Load env
for ENV_FILE in "$ROOT_DIR/.env.local" "$ROOT_DIR/.env" "$ROOT_DIR/dashboard/.env.local" "$ROOT_DIR/dashboard/.env"; do
  if [ -f "$ENV_FILE" ]; then
    echo "Loading $ENV_FILE"
    set -a; source "$ENV_FILE"; set +a
  fi
done

port_in_use() {
  local P=$1
  if command -v lsof >/dev/null 2>&1; then
    lsof -ti tcp:"$P" >/dev/null 2>&1 && return 0 || return 1
  elif command -v nc >/dev/null 2>&1; then
    nc -z localhost "$P" >/dev/null 2>&1 && return 0 || return 1
  else
    # Best effort: assume free
    return 1
  fi
}

# Free common dev ports before starting (avoid EADDRINUSE)
kill_port() {
  PORT=$1
  if port_in_use "$PORT"; then
    lsof -ti :"$PORT" | xargs kill -9
  fi
}

# Determine configured ports (defaults)
FASTAPI_PORT=${FASTAPI_PORT:-8000}
DASHBOARD_PORT=${DASHBOARD_PORT:-3000}

kill_port "$DASHBOARD_PORT"
kill_port "$FASTAPI_PORT" 

# Function to cleanup background processes on exit
cleanup() {
    echo ""
    echo "Shutting down services..."
    kill $FASTAPI_PID $DASHBOARD_PID 2>/dev/null
    exit 0
}

trap cleanup SIGINT SIGTERM

# Check if Python virtual environment exists
if [ ! -d "$ROOT_DIR/.venv" ]; then
    echo "Setting up Python virtual environment..."
    python3 -m venv "$ROOT_DIR/.venv"
fi

# Activate virtual environment and install dependencies
echo "Activating Python environment and installing dependencies..."
source "$ROOT_DIR/.venv/bin/activate"

REQS_FILE="$ROOT_DIR/requirements.txt"
if [ ! -f "$REQS_FILE" ]; then
    echo "Error: requirements.txt not found at $REQS_FILE"
    echo "Current directory: $(pwd)"
    echo "Script directory: $SCRIPT_DIR"
    echo "Project root: $ROOT_DIR"
    exit 1
fi

pip install -q -r "$REQS_FILE"

# Start FastAPI backend (force port explicitly for this process)
echo "Starting FastAPI backend on http://localhost:$FASTAPI_PORT..."
PORT="$FASTAPI_PORT" python "$ROOT_DIR/backend/main.py" &
FASTAPI_PID=$!

# Wait a moment for FastAPI to start
sleep 3

# Check if FastAPI is running
if ! curl -s http://localhost:8000 > /dev/null; then
    echo "Error: FastAPI backend failed to start"
    kill $FASTAPI_PID 2>/dev/null
    exit 1
fi

# Setup Prisma database
echo "Setting up Prisma database..."
cd "$ROOT_DIR/dashboard"
npx prisma generate
npx prisma db push

# Start Next.js dashboard
echo "Starting Next.js dashboard on http://localhost:$DASHBOARD_PORT..."
PORT="$DASHBOARD_PORT" yarn dev &
DASHBOARD_PID=$!

# Wait for dashboard to start
sleep 5

echo ""
echo "System started successfully!"
echo "FastAPI Backend: http://localhost:$FASTAPI_PORT"
echo "Dashboard: http://localhost:$DASHBOARD_PORT"
echo "API Docs: http://localhost:8000/docs"
echo ""
echo "Press Ctrl+C to stop all services"

# Wait for processes
wait
