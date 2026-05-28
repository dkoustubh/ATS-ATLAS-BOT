-- Enable pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Master list of all employees (populated from Excel)
CREATE TABLE IF NOT EXISTS master_employees (
    employee_id VARCHAR(20) PRIMARY KEY,
    employee_name TEXT NOT NULL,
    department_name TEXT NOT NULL
);

-- Master list of departments and their HODs (populated from Excel)
CREATE TABLE IF NOT EXISTS master_departments (
    department_name TEXT PRIMARY KEY,
    hod_name TEXT NOT NULL,
    hod_employee_id VARCHAR(20)
);

-- Master list of projects and their codes (populated from Excel)
CREATE TABLE IF NOT EXISTS master_projects (
    project_code VARCHAR(50) PRIMARY KEY,
    project_name TEXT NOT NULL,
    client_name TEXT
);

-- Table to store user registrations and roles
CREATE TABLE IF NOT EXISTS users (
    chat_id SERIAL,
    telegram_id BIGINT PRIMARY KEY,
    employee_id VARCHAR(20) UNIQUE,
    employee_name TEXT NOT NULL,
    department_name TEXT,
    role VARCHAR(20) NOT NULL, -- 'employee', 'hod', 'management', 'admin'
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- Table to store metadata, AI summaries, and embeddings of uploaded documents
CREATE TABLE IF NOT EXISTS uploads (
    id SERIAL PRIMARY KEY,
    employee_id VARCHAR(20),
    employee_name TEXT NOT NULL,
    department_name TEXT NOT NULL,
    project_code TEXT NOT NULL,
    project_name TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL, -- Reference to the file path on the NAS
    file_type VARCHAR(20) NOT NULL, -- 'pdf', 'xlsx', 'pptx', 'image', 'text'
    comments TEXT,
    ai_summary TEXT,
    metadata JSONB,
    embedding vector(768), -- Embedding vector for RAG (768 dimensions for nomic-embed-text)
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- GIN index for fast metadata queries
CREATE INDEX IF NOT EXISTS idx_uploads_metadata 
ON uploads USING gin (metadata);

-- Table to store HOD project updates
CREATE TABLE IF NOT EXISTS project_status_updates (
    id SERIAL PRIMARY KEY,
    project_code VARCHAR(50) NOT NULL,
    project_name TEXT NOT NULL,
    department_name TEXT NOT NULL,
    hod_name TEXT NOT NULL,
    progress VARCHAR(20) NOT NULL, -- e.g. "50%"
    comments TEXT,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- Index for HOD updates to quickly retrieve the latest status
CREATE INDEX IF NOT EXISTS idx_project_status_updates_latest 
ON project_status_updates (project_code, department_name, created_at DESC);

-- HNSW vector index for similarity search
CREATE INDEX IF NOT EXISTS idx_uploads_embedding_hnsw 
ON uploads USING hnsw (embedding vector_cosine_ops);

-- Indexes for master table lookups
CREATE INDEX IF NOT EXISTS idx_master_employees_name_lower 
ON master_employees (LOWER(employee_name));

CREATE INDEX IF NOT EXISTS idx_master_projects_search 
ON master_projects (LOWER(project_code), LOWER(project_name));
