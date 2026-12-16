-- Migration 001: Initial schema for StagedBatchManager
-- Creates batches and batch_papers tables, plus schema_versions for migration tracking.

CREATE TABLE IF NOT EXISTS schema_versions (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS batches (
    batch_id TEXT PRIMARY KEY,
    rubric TEXT,
    engine TEXT,
    status TEXT,
    current_phase INTEGER DEFAULT 0,
    total_papers INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS batch_papers (
    job_id TEXT PRIMARY KEY,
    batch_id TEXT,
    filename TEXT,
    file_path TEXT,
    ocr_text TEXT,
    marks REAL,
    max_marks REAL,
    percentage REAL,
    confidence REAL,
    confidence_level TEXT,
    feedback TEXT,
    status TEXT,
    error_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(batch_id) REFERENCES batches(batch_id)
);
