from datetime import datetime, timezone

from bd_master.database.repository import SQLiteRepository


def test_existing_review_action_requests_table_gains_contact_create_without_losing_rows(tmp_path):
    database = tmp_path / "legacy-review-actions.sqlite3"
    repository = SQLiteRepository(database)
    now = datetime.now(timezone.utc).isoformat()
    issuer = "https://issuer.example/tenant"
    subject = "existing-maker"
    tenant = "tenant-1"

    # Recreate the previous allowlist constraint to simulate an already-deployed
    # database whose CREATE TABLE IF NOT EXISTS statement cannot be upgraded.
    with repository._connect() as connection:
        connection.execute(
            """INSERT INTO reviewer_principals(
                   issuer,subject,tenant_id,enabled,created_at,updated_at
               ) VALUES(?,?,?,1,?,?)""",
            (issuer, subject, tenant, now, now),
        )
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript("""
            DROP TRIGGER IF EXISTS trg_review_action_requests_immutable;
            DROP TRIGGER IF EXISTS trg_review_action_requests_no_delete;
            DROP INDEX IF EXISTS idx_review_action_requests_pending;
            DROP TABLE review_action_requests;
            CREATE TABLE review_action_requests (
                request_id TEXT PRIMARY KEY,
                maker_issuer TEXT NOT NULL,
                maker_subject TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                operation TEXT NOT NULL CHECK(operation IN (
                    'signal.promote','evidence.create','reviewed_metric.create',
                    'payment_claim.review','hft_corroboration.review',
                    'crypto_payment_corroboration.review','first_party_verification.review',
                    'hft_independent_evidence.review','public_contact.review'
                )),
                payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK(status IN ('PENDING','APPROVED','REJECTED')),
                created_at TEXT NOT NULL,
                decided_at TEXT,
                decided_by_issuer TEXT,
                decided_by_subject TEXT,
                FOREIGN KEY(maker_issuer,maker_subject)
                    REFERENCES reviewer_principals(issuer,subject),
                FOREIGN KEY(decided_by_issuer,decided_by_subject)
                    REFERENCES reviewer_principals(issuer,subject),
                CHECK(
                    (status='PENDING' AND decided_at IS NULL
                      AND decided_by_issuer IS NULL AND decided_by_subject IS NULL)
                    OR
                    (status<>'PENDING' AND decided_at IS NOT NULL
                      AND decided_by_issuer IS NOT NULL AND decided_by_subject IS NOT NULL)
                )
            );
        """)
        connection.execute(
            """INSERT INTO review_action_requests(
                   request_id,maker_issuer,maker_subject,tenant_id,operation,
                   payload_json,notes,status,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("legacy-request-1", issuer, subject, tenant, "public_contact.review",
             "{}", "Existing pending request", "PENDING", now),
        )
        connection.commit()
        connection.execute("PRAGMA foreign_keys = ON")

    # Opening an existing database must migrate the CHECK constraint in place.
    upgraded = SQLiteRepository(database)
    with upgraded._connect() as connection:
        existing = connection.execute(
            "SELECT operation,notes FROM review_action_requests WHERE request_id=?",
            ("legacy-request-1",),
        ).fetchone()
        assert tuple(existing) == ("public_contact.review", "Existing pending request")

        connection.execute(
            """INSERT INTO review_action_requests(
                   request_id,maker_issuer,maker_subject,tenant_id,operation,
                   payload_json,notes,status,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("contact-create-1", issuer, subject, tenant, "contact.create",
             "{}", "New protected contact request", "PENDING", now),
        )

    # Reinitialization is idempotent and preserves both legacy and new rows.
    SQLiteRepository(database)
    with upgraded._connect() as connection:
        operations = {
            row["request_id"]: row["operation"]
            for row in connection.execute(
                "SELECT request_id,operation FROM review_action_requests"
            )
        }
    assert operations == {
        "legacy-request-1": "public_contact.review",
        "contact-create-1": "contact.create",
    }
