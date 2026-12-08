-- Universal Document Intelligence and Extraction Platform
-- PostgreSQL Database Schema

CREATE TABLE IF NOT EXISTS documents (
    id VARCHAR(36) PRIMARY KEY,
    sr_no SERIAL,
    filename VARCHAR(255) NOT NULL,
    file_type VARCHAR(50) NOT NULL,
    file_path VARCHAR(500) NOT NULL,
    file_size BIGINT NOT NULL,
    document_type VARCHAR(100) DEFAULT 'unclassified',
    status VARCHAR(50) DEFAULT 'pending',
    page_count INTEGER DEFAULT 1,
    raw_text TEXT,
    normalized_json JSONB,
    metadata_json JSONB,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS document_audit (
    id BIGSERIAL PRIMARY KEY,
    document_id VARCHAR(36) REFERENCES documents(id) ON DELETE CASCADE,
    action VARCHAR(100) NOT NULL,
    details JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGSERIAL PRIMARY KEY,
    document_id VARCHAR(36) REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER,
    chunk_index INTEGER,
    content TEXT NOT NULL,
    embedding JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Operational & Search Indexes
CREATE INDEX IF NOT EXISTS idx_documents_sr_no ON documents(sr_no);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_doc_type ON documents(document_type);
CREATE INDEX IF NOT EXISTS idx_documents_created_at ON documents(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_documents_filename ON documents(filename);
CREATE INDEX IF NOT EXISTS idx_documents_jsonb ON documents USING GIN (normalized_json);
CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks(document_id);

-- Isolated Vehicle ANPR Tables
CREATE TABLE IF NOT EXISTS vehicle_recognition (
    sr_no SERIAL PRIMARY KEY,
    id VARCHAR(36) UNIQUE NOT NULL,
    filename VARCHAR(255) NOT NULL,
    original_image_path VARCHAR(500) NOT NULL,
    status VARCHAR(50) DEFAULT 'completed',
    total_plates INTEGER DEFAULT 0,
    primary_plate VARCHAR(32),
    processing_ms INTEGER DEFAULT 0,
    result_json JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS vehicle_plates (
    id BIGSERIAL PRIMARY KEY,
    recognition_sr_no INTEGER REFERENCES vehicle_recognition(sr_no) ON DELETE CASCADE,
    plate_index INTEGER DEFAULT 0,
    plate_number VARCHAR(32),
    formatted_plate VARCHAR(48),
    state_code VARCHAR(16),
    rto_code VARCHAR(16),
    series VARCHAR(16),
    number VARCHAR(16),
    raw_ocr VARCHAR(64),
    corrected_ocr VARCHAR(64),
    plate_layout VARCHAR(32),
    detection_confidence DOUBLE PRECISION DEFAULT 0.0,
    ocr_confidence DOUBLE PRECISION DEFAULT 0.0,
    verification_status VARCHAR(32),
    bbox JSONB,
    obb_points JSONB,
    crop_path VARCHAR(500),
    preprocessed_path VARCHAR(500),
    engine_used VARCHAR(64),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_vehicle_rec_created_at ON vehicle_recognition(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_vehicle_plates_rec_sr ON vehicle_plates(recognition_sr_no);
CREATE INDEX IF NOT EXISTS idx_vehicle_plates_number ON vehicle_plates(plate_number);

