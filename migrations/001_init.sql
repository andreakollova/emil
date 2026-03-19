-- Emil — Sportqo database schema
-- Run this once after creating your PostgreSQL database on Render.com

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- contacts
CREATE TABLE IF NOT EXISTS contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    club_name VARCHAR(255) NOT NULL,
    contact_name VARCHAR(255),
    gender VARCHAR(10) DEFAULT 'unknown' CHECK (gender IN ('male', 'female', 'unknown')),
    sport VARCHAR(100),
    city VARCHAR(100),
    country VARCHAR(100) DEFAULT 'Slovensko',
    email VARCHAR(255) UNIQUE NOT NULL,
    source_url VARCHAR(500),
    status VARCHAR(20) DEFAULT 'new' CHECK (status IN ('new','contacted','replied','escalated','unsubscribed','no_response')),
    created_at TIMESTAMP DEFAULT NOW()
);

-- emails
CREATE TABLE IF NOT EXISTS emails (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contact_id UUID NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    direction VARCHAR(10) NOT NULL CHECK (direction IN ('outbound', 'inbound')),
    subject VARCHAR(500),
    body TEXT,
    sent_at TIMESTAMP,
    received_at TIMESTAMP,
    scheduled_for TIMESTAMP,
    is_sent BOOLEAN DEFAULT FALSE,
    is_read BOOLEAN DEFAULT FALSE,
    thread_id VARCHAR(255),
    message_id VARCHAR(255),
    in_reply_to VARCHAR(255),
    agent VARCHAR(10) CHECK (agent IN ('jakub', 'janka')),
    sequence_number INTEGER DEFAULT 1
);

-- email_queue
CREATE TABLE IF NOT EXISTS email_queue (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contact_id UUID NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    generated_body TEXT,
    subject VARCHAR(500),
    agent VARCHAR(10) CHECK (agent IN ('jakub', 'janka')),
    sequence_number INTEGER DEFAULT 1,
    status VARCHAR(20) DEFAULT 'pending' CHECK (status IN ('pending','approved','sent','cancelled')),
    created_at TIMESTAMP DEFAULT NOW(),
    approved_at TIMESTAMP,
    sent_at TIMESTAMP
);

-- scraped_sites
CREATE TABLE IF NOT EXISTS scraped_sites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url VARCHAR(500),
    club_name VARCHAR(255),
    sport VARCHAR(100),
    city VARCHAR(100),
    country VARCHAR(100) DEFAULT 'Slovensko',
    email_found VARCHAR(255),
    scraped_at TIMESTAMP DEFAULT NOW(),
    added_to_contacts BOOLEAN DEFAULT FALSE
);

-- settings
CREATE TABLE IF NOT EXISTS settings (
    key VARCHAR(100) PRIMARY KEY,
    value VARCHAR(500)
);

-- Default settings
INSERT INTO settings (key, value) VALUES
    ('auto_send', 'false'),
    ('auto_reply', 'false'),
    ('reply_delay_hours', '3'),
    ('daily_send_time', '09:00'),
    ('daily_limit', '20'),
    ('warmup_start_date', '')
ON CONFLICT (key) DO NOTHING;

-- agent_logs
CREATE TABLE IF NOT EXISTS agent_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    action VARCHAR(50) NOT NULL,
    agent VARCHAR(20),
    contact_id UUID,
    details JSONB,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_contacts_email ON contacts(email);
CREATE INDEX IF NOT EXISTS idx_contacts_status ON contacts(status);
CREATE INDEX IF NOT EXISTS idx_emails_contact_id ON emails(contact_id);
CREATE INDEX IF NOT EXISTS idx_emails_message_id ON emails(message_id);
CREATE INDEX IF NOT EXISTS idx_emails_direction ON emails(direction);
CREATE INDEX IF NOT EXISTS idx_email_queue_status ON email_queue(status);
CREATE INDEX IF NOT EXISTS idx_email_queue_contact_id ON email_queue(contact_id);
CREATE INDEX IF NOT EXISTS idx_agent_logs_action ON agent_logs(action);
CREATE INDEX IF NOT EXISTS idx_agent_logs_created_at ON agent_logs(created_at);
