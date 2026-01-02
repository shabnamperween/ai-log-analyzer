-- ===========================================
-- AI Log Analyzer - Database Initialization
-- ===========================================

-- Create extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";

-- Create indexes for text search (optional, for better search performance)
-- These will be created by SQLAlchemy, but we ensure the extension is available

-- Grant permissions (adjust as needed)
-- GRANT ALL PRIVILEGES ON DATABASE log_analyzer TO postgres;

-- Log initialization
DO $$
BEGIN
    RAISE NOTICE 'Database initialized for AI Log Analyzer';
END $$;

