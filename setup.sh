#!/bin/bash
set -e

echo "=== System dependency setup for ATS ATLAS BOT ==="

# 1. Install Postgresql and pgvector via brew
if ! brew list | grep -q "^postgresql"; then
    echo "Installing postgresql..."
    brew install postgresql || echo "Postgresql installation warning"
else
    echo "Postgresql is already installed."
fi

if ! brew list | grep -q "^pgvector"; then
    echo "Installing pgvector..."
    brew install pgvector || echo "pgvector installation warning"
else
    echo "pgvector is already installed."
fi

# 2. Start PostgreSQL service
echo "Starting PostgreSQL service via brew..."
brew services start postgresql || echo "PostgreSQL service is already running or failed to start"

# Wait a moment for PostgreSQL to start
echo "Waiting for database server to start..."
sleep 5

# 3. Create database if it doesn't exist
# We will check if postgres is reachable and create the database 'atlas_rfq'
echo "Initializing database..."
# Check if database exists, create if not
if ! psql -lqt | cut -d \| -f 1 | grep -qw "atlas_rfq"; then
    echo "Creating database 'atlas_rfq'..."
    createdb atlas_rfq || psql -d postgres -c "CREATE DATABASE atlas_rfq;"
else
    echo "Database 'atlas_rfq' already exists."
fi

# 4. Install uv and sync dependencies
if ! command -v uv &>/dev/null; then
    echo "Installing uv (Astral) package manager..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi

echo "Installing Python dependencies via uv sync..."
uv sync

# 5. Apply database schema
echo "Applying database schema..."
psql -d atlas_rfq -f db/schema.sql

echo "=== Setup complete! ==="
