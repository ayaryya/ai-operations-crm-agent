"""Frozen initial PostgreSQL schema. Existing databases require verified adoption."""

from alembic import op
import sqlalchemy as sa

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None
STATEMENTS = [
    "CREATE TYPE user_role AS ENUM ('ADMIN', 'SALES_MANAGER', 'SALES_AGENT', 'EMPLOYEE')",
    "CREATE TYPE lead_source AS ENUM ('MANUAL', 'WEBSITE', 'EMAIL', 'REFERRAL', 'OTHER')",
    "CREATE TYPE lead_status AS ENUM ('NEW', 'CONTACTED', 'QUALIFIED', 'DISQUALIFIED', 'CONVERTED')",
    "CREATE TYPE appointment_status AS ENUM ('SCHEDULED', 'COMPLETED', 'CANCELLED', 'NO_SHOW')",
    "CREATE TYPE calendar_sync_status AS ENUM ('NOT_SYNCED', 'PENDING', 'SYNCED', 'FAILED')",
    "CREATE TYPE outbound_email_status AS ENUM ('PENDING_APPROVAL', 'APPROVED', 'SENDING', 'SENT', 'FAILED', 'REJECTED')",
    "\nCREATE TABLE accounts (\n\tid SERIAL NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\tsector VARCHAR(100), \n\tyear_established INTEGER, \n\trevenue NUMERIC(18, 2), \n\temployee_count INTEGER, \n\toffice_location VARCHAR(150), \n\tparent_account_id INTEGER, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(parent_account_id) REFERENCES accounts (id) ON DELETE SET NULL\n)\n\n",
    "CREATE UNIQUE INDEX ix_accounts_name ON accounts (name)",
    "\nCREATE TABLE employees (\n\tid SERIAL NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\trole VARCHAR(50) NOT NULL, \n\tregional_office VARCHAR(100), \n\tmanager_id INTEGER, \n\tis_active BOOLEAN NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(manager_id) REFERENCES employees (id) ON DELETE SET NULL\n)\n\n",
    "CREATE INDEX ix_employees_manager_id ON employees (manager_id)",
    "CREATE UNIQUE INDEX ix_employees_name ON employees (name)",
    "\nCREATE TABLE products (\n\tid SERIAL NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\tseries VARCHAR(100), \n\tsales_price NUMERIC(12, 2) NOT NULL, \n\tPRIMARY KEY (id)\n)\n\n",
    "CREATE UNIQUE INDEX ix_products_name ON products (name)",
    "\nCREATE TABLE opportunities (\n\tid SERIAL NOT NULL, \n\texternal_id VARCHAR(50) NOT NULL, \n\temployee_id INTEGER NOT NULL, \n\tproduct_id INTEGER NOT NULL, \n\taccount_id INTEGER, \n\tdeal_stage VARCHAR(30) NOT NULL, \n\tengage_date DATE, \n\tclose_date DATE, \n\tclose_value NUMERIC(14, 2), \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_opportunities_deal_stage CHECK (deal_stage IN ('Prospecting', 'Engaging', 'Won', 'Lost')), \n\tFOREIGN KEY(employee_id) REFERENCES employees (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(product_id) REFERENCES products (id) ON DELETE RESTRICT, \n\tFOREIGN KEY(account_id) REFERENCES accounts (id) ON DELETE SET NULL\n)\n\n",
    "CREATE INDEX ix_opportunities_deal_stage ON opportunities (deal_stage)",
    "CREATE INDEX ix_opportunities_product_id ON opportunities (product_id)",
    "CREATE INDEX ix_opportunities_account_id ON opportunities (account_id)",
    "CREATE UNIQUE INDEX ix_opportunities_external_id ON opportunities (external_id)",
    "CREATE INDEX ix_opportunities_employee_id ON opportunities (employee_id)",
    "\nCREATE TABLE users (\n\tid SERIAL NOT NULL, \n\temail VARCHAR(255) NOT NULL, \n\tpassword_hash VARCHAR(255) NOT NULL, \n\trole user_role NOT NULL, \n\tis_active BOOLEAN NOT NULL, \n\temployee_id INTEGER, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(employee_id) REFERENCES employees (id)\n)\n\n",
    "CREATE UNIQUE INDEX ix_users_email ON users (email)",
    "\nCREATE TABLE leads (\n\tid SERIAL NOT NULL, \n\tfull_name VARCHAR(255) NOT NULL, \n\temail VARCHAR(255), \n\tphone VARCHAR(50), \n\tcompany_name VARCHAR(255), \n\tsource lead_source NOT NULL, \n\tstatus lead_status NOT NULL, \n\tassigned_employee_id INTEGER, \n\tcreated_by_user_id INTEGER NOT NULL, \n\tnotes TEXT, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tconverted_opportunity_id INTEGER, \n\tlast_contacted_at TIMESTAMP WITH TIME ZONE, \n\tnext_follow_up_at TIMESTAMP WITH TIME ZONE, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(assigned_employee_id) REFERENCES employees (id), \n\tFOREIGN KEY(created_by_user_id) REFERENCES users (id), \n\tFOREIGN KEY(converted_opportunity_id) REFERENCES opportunities (id)\n)\n\n",
    "CREATE INDEX ix_leads_created_by_user_id ON leads (created_by_user_id)",
    "CREATE INDEX ix_leads_email ON leads (email)",
    "CREATE INDEX ix_leads_next_follow_up_at ON leads (next_follow_up_at)",
    "CREATE UNIQUE INDEX ix_leads_converted_opportunity_id ON leads (converted_opportunity_id)",
    "CREATE INDEX ix_leads_assigned_employee_id ON leads (assigned_employee_id)",
    "CREATE INDEX ix_leads_phone ON leads (phone)",
    "CREATE INDEX ix_leads_last_contacted_at ON leads (last_contacted_at)",
    "\nCREATE TABLE google_calendar_connections (\n\tid SERIAL NOT NULL, \n\tuser_id INTEGER NOT NULL, \n\tgoogle_account_id VARCHAR(255), \n\tgoogle_email VARCHAR(255), \n\taccess_token_encrypted TEXT, \n\trefresh_token_encrypted TEXT, \n\ttoken_expires_at TIMESTAMP WITH TIME ZONE, \n\tscopes TEXT, \n\tis_active BOOLEAN NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(user_id) REFERENCES users (id)\n)\n\n",
    "CREATE UNIQUE INDEX ix_google_calendar_connections_user_id ON google_calendar_connections (user_id)",
    "\nCREATE TABLE google_calendar_oauth_states (\n\tid SERIAL NOT NULL, \n\tuser_id INTEGER NOT NULL, \n\tstate_hash VARCHAR(64) NOT NULL, \n\tcode_verifier_encrypted TEXT NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(user_id) REFERENCES users (id), \n\tUNIQUE (state_hash)\n)\n\n",
    "CREATE INDEX ix_google_calendar_oauth_states_user_id ON google_calendar_oauth_states (user_id)",
    "\nCREATE TABLE appointments (\n\tcancelled_at TIMESTAMP WITH TIME ZONE, \n\tcancelled_by_user_id INTEGER, \n\tcancellation_reason TEXT, \n\tgoogle_calendar_id VARCHAR(255), \n\tcalendar_sync_attempts INTEGER NOT NULL, \n\tcalendar_last_attempt_at TIMESTAMP WITH TIME ZONE, \n\tid SERIAL NOT NULL, \n\tlead_id INTEGER NOT NULL, \n\temployee_id INTEGER NOT NULL, \n\tscheduled_start TIMESTAMP WITH TIME ZONE NOT NULL, \n\tscheduled_end TIMESTAMP WITH TIME ZONE NOT NULL, \n\tstatus appointment_status NOT NULL, \n\tcreated_by_user_id INTEGER NOT NULL, \n\tnotes TEXT, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tgoogle_event_id VARCHAR(255), \n\tcalendar_sync_status calendar_sync_status NOT NULL, \n\tcalendar_sync_error TEXT, \n\tcalendar_synced_at TIMESTAMP WITH TIME ZONE, \n\tcalendar_sync_version INTEGER DEFAULT '1' NOT NULL, \n\tcalendar_sync_operation VARCHAR(10), \n\tcalendar_sync_version_attempts INTEGER DEFAULT '0' NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT ck_appointment_valid_time CHECK (scheduled_end > scheduled_start), \n\tCONSTRAINT uq_appointment_google_event UNIQUE (google_calendar_id, google_event_id), \n\tCONSTRAINT ex_appointment_employee_overlap EXCLUDE USING gist (employee_id WITH =, tstzrange(scheduled_start, scheduled_end, '[)') WITH &&) WHERE (status = 'SCHEDULED'), \n\tFOREIGN KEY(cancelled_by_user_id) REFERENCES users (id), \n\tFOREIGN KEY(lead_id) REFERENCES leads (id), \n\tFOREIGN KEY(employee_id) REFERENCES employees (id), \n\tFOREIGN KEY(created_by_user_id) REFERENCES users (id)\n)\n\n",
    "CREATE INDEX ix_appointments_scheduled_start ON appointments (scheduled_start)",
    "CREATE INDEX ix_appointments_lead_id ON appointments (lead_id)",
    "CREATE INDEX ix_appointments_employee_id ON appointments (employee_id)",
    "CREATE INDEX ix_appointments_created_by_user_id ON appointments (created_by_user_id)",
    "CREATE INDEX ix_appointments_google_event_id ON appointments (google_event_id)",
    "CREATE INDEX ix_appointment_employee_schedule ON appointments (employee_id, scheduled_start, scheduled_end)",
    "\nCREATE TABLE outbound_emails (\n\tid SERIAL NOT NULL, \n\tlead_id INTEGER NOT NULL, \n\trecipient_email VARCHAR(255) NOT NULL, \n\tsubject VARCHAR(500) NOT NULL, \n\tbody TEXT NOT NULL, \n\tstatus outbound_email_status NOT NULL, \n\tcreated_by_user_id INTEGER NOT NULL, \n\tapproved_by_user_id INTEGER, \n\texternal_message_id VARCHAR(255), \n\tautomation_error TEXT, \n\tapproved_at TIMESTAMP WITH TIME ZONE, \n\tsent_at TIMESTAMP WITH TIME ZONE, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tidempotency_key VARCHAR(160), \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(lead_id) REFERENCES leads (id), \n\tFOREIGN KEY(created_by_user_id) REFERENCES users (id), \n\tFOREIGN KEY(approved_by_user_id) REFERENCES users (id)\n)\n\n",
    "CREATE INDEX ix_outbound_emails_external_message_id ON outbound_emails (external_message_id)",
    "CREATE UNIQUE INDEX ix_outbound_emails_idempotency_key ON outbound_emails (idempotency_key)",
    "CREATE INDEX ix_outbound_emails_status ON outbound_emails (status)",
    "CREATE INDEX ix_outbound_emails_created_by_user_id ON outbound_emails (created_by_user_id)",
    "CREATE INDEX ix_outbound_emails_lead_id ON outbound_emails (lead_id)",
]


def upgrade():
    connection = op.get_bind()
    tables = set(sa.inspect(connection).get_table_names()) - {"alembic_version"}
    if tables:
        raise RuntimeError(
            "Existing tables found. Back up, compare schema and use verified adoption; never blindly stamp."
        )
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    for statement in STATEMENTS:
        op.execute(sa.text(statement))


def downgrade():
    raise RuntimeError(
        "Baseline downgrade would delete data. Restore a verified backup into a new database instead."
    )
