"""Create only CollectCRM business tables and grant narrow access."""

from alembic import op

revision = "crm_001"
down_revision = None


def upgrade() -> None:
    op.execute("""CREATE TABLE agents(
        id uuid PRIMARY KEY, employee_code varchar(32) UNIQUE NOT NULL,
        name varchar(100) NOT NULL, team varchar(32) NOT NULL, is_active boolean NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""CREATE TABLE customers(
        id uuid PRIMARY KEY, customer_code varchar(32) UNIQUE NOT NULL,
        display_name varchar(100) NOT NULL, assigned_agent_id uuid NOT NULL REFERENCES agents,
        account_status text NOT NULL CHECK(account_status IN ('OPEN','CLOSED')),
        outstanding_amount_minor bigint NOT NULL CHECK(outstanding_amount_minor>=0),
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX customers_agent ON customers(assigned_agent_id,id)")
    op.execute("""CREATE TABLE payments(
        id uuid PRIMARY KEY, transaction_reference varchar(64) UNIQUE NOT NULL,
        customer_id uuid NOT NULL REFERENCES customers, agent_id uuid NOT NULL REFERENCES agents,
        amount_minor bigint NOT NULL CHECK(amount_minor>0), currency text NOT NULL CHECK(currency='INR'),
        status text NOT NULL CHECK(status IN ('SETTLED','FAILED','PENDING','REFUNDED')),
        transaction_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX payments_time ON payments(transaction_at,id)")
    op.execute("CREATE INDEX payments_agent ON payments(agent_id,transaction_at)")
    op.execute("""CREATE TABLE policies(
        id uuid PRIMARY KEY, code text NOT NULL, version int NOT NULL CHECK(version>0),
        effective_at timestamptz NOT NULL, description text NOT NULL, authority text NOT NULL,
        approved boolean NOT NULL, timezone text NOT NULL CHECK(timezone='Asia/Kolkata'),
        opens time NOT NULL, closes time NOT NULL CHECK(closes>opens),
        UNIQUE(code,version))""")
    op.execute("""CREATE TABLE calls(
        id uuid PRIMARY KEY, customer_id uuid NOT NULL REFERENCES customers,
        agent_id uuid NOT NULL REFERENCES agents, attempted_at timestamptz NOT NULL,
        policy_id uuid NOT NULL REFERENCES policies,
        status text NOT NULL CHECK(status IN ('COMPLETED','DENIED')),
        duration_seconds int NOT NULL CHECK(duration_seconds>=0),
        outcome text NOT NULL CHECK(outcome IN ('CONNECTED','NO_ANSWER','BLOCKED')),
        policy_decision text NOT NULL CHECK(policy_decision IN ('ALLOW','OUTSIDE_HOURS')),
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK ((status='DENIED')=(policy_decision='OUTSIDE_HOURS')),
        CHECK ((status='DENIED')=(outcome='BLOCKED')))""")
    op.execute("CREATE INDEX calls_agent ON calls(agent_id,attempted_at)")
    op.execute("""CREATE TABLE activities(
        id uuid PRIMARY KEY, agent_id uuid NOT NULL REFERENCES agents,
        activity_type text NOT NULL CHECK(activity_type IN ('CUSTOMER_CALL','CALL_SUMMARY','CUSTOMER_SEARCH','REPORT_PREPARATION','MANUAL_DATA_ENTRY')),
        started_at timestamptz NOT NULL, duration_seconds int NOT NULL CHECK(duration_seconds>0),
        related_customer_id uuid REFERENCES customers,
        created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX activities_agent ON activities(agent_id,started_at)")
    op.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO crm_api,crm_diagnostic")
    op.execute(
        "GRANT SELECT ON agents,customers,payments,policies,calls,activities TO crm_api,crm_diagnostic"
    )
    op.execute("GRANT INSERT ON calls TO crm_api")


def downgrade() -> None:
    for name in ("activities", "calls", "policies", "payments", "customers", "agents"):
        op.drop_table(name)
