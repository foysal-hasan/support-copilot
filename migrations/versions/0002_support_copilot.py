"""Support copilot: documents, passages, tickets and votes, each visible only to its organization."""

from alembic import op

revision = "0002"
down_revision = "0001"

TABLES = ("support_documents", "support_passages", "support_tickets", "support_votes")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE support_documents (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        title text NOT NULL,
        body text NOT NULL,
        indexed_at timestamptz,
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON support_documents (org_id, id);
    CREATE TABLE support_passages (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        document_id uuid NOT NULL REFERENCES support_documents ON DELETE CASCADE,
        title text NOT NULL,
        heading text NOT NULL,
        content text NOT NULL,
        terms text[] NOT NULL,
        embedding vector(384)
    );
    CREATE INDEX ON support_passages (org_id);
    CREATE INDEX ON support_passages (document_id);
    CREATE TABLE support_tickets (
        id uuid PRIMARY KEY DEFAULT uuidv7(),
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        subject text NOT NULL,
        body text NOT NULL,
        status text NOT NULL DEFAULT 'working'
            CHECK (status IN ('working', 'review', 'approved', 'escalated', 'resolved')),
        run int NOT NULL DEFAULT 1,
        reason text,
        result jsonb NOT NULL DEFAULT '{}',
        reply text,
        edited boolean,
        handled_by text,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ON support_tickets (org_id, id DESC);
    CREATE INDEX ON support_tickets (org_id, status, id DESC);
    CREATE TABLE support_votes (
        org_id uuid NOT NULL REFERENCES organizations ON DELETE CASCADE,
        ticket_id uuid NOT NULL REFERENCES support_tickets ON DELETE CASCADE,
        passage_id uuid NOT NULL REFERENCES support_passages ON DELETE CASCADE,
        helpful boolean NOT NULL,
        question_terms text[] NOT NULL,
        voted_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (ticket_id, passage_id)
    );
    CREATE INDEX ON support_votes (org_id, voted_at DESC);
    CREATE INDEX ON support_votes (passage_id);
    """)
    for table in TABLES:
        # Without app.org_id the setting is NULL or empty, no row matches, and nothing leaks.
        op.execute(f"""
        ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
        CREATE POLICY own_organization ON {table} TO app
            USING (org_id = nullif(current_setting('app.org_id', true), '')::uuid)
            WITH CHECK (org_id = nullif(current_setting('app.org_id', true), '')::uuid);
        """)


def downgrade() -> None:
    op.execute(f"DROP TABLE {', '.join(reversed(TABLES))}")
