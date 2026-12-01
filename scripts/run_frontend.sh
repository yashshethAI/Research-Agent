#!/usr/bin/env bash
# Launch React + TypeScript Frontend Dashboard (Vite)
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"

cd "${ROOT_DIR}/frontend"

if [ ! -d "node_modules" ]; then
    echo "📦 Installing frontend Node dependencies..."
    npm install
fi

echo "⚖️ Starting GST Practice Copilot React UI on http://localhost:5173..."
exec npm run dev
