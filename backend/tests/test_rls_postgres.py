import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.core.config import get_settings


@pytest.mark.skipif(
    os.getenv("RUN_PG_RLS_TEST") != "1",
    reason="Set RUN_PG_RLS_TEST=1 with a configured Supabase/PostgreSQL DATABASE_URL to run live RLS verification.",
)
def test_postgres_rls_isolates_user_a_from_user_b() -> None:
    """
    Verify on real Supabase PostgreSQL (inside a rolled-back transaction) that
    when ROLE is switched to `authenticated` and `request.jwt.claim.sub` is set
    to User A, User A can read own records and sees 0 rows belonging to User B.
    """
    settings = get_settings()
    database_url = settings.effective_database_url
    assert database_url, "DATABASE_URL must be configured when RUN_PG_RLS_TEST=1"

    engine = create_engine(database_url)
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    wallet_a = uuid.uuid4()
    wallet_b = uuid.uuid4()
    project_a = uuid.uuid4()
    project_b = uuid.uuid4()
    now = datetime.now(timezone.utc)
    next_reset = now + timedelta(hours=24)

    with engine.connect() as conn:
        trans = conn.begin()
        try:
            # Temporarily bypass auth.users FK only if auth.users is enforced in Supabase:
            # Check if auth.users exists; if so, insert test auth.users rows inside the rolled-back transaction.
            has_auth_users = conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema='auth' AND table_name='users')"
                )
            ).scalar()

            if has_auth_users:
                conn.execute(
                    text(
                        """
                        INSERT INTO auth.users (id, instance_id, email, aud, role, created_at, updated_at)
                        VALUES (:ua, '00000000-0000-0000-0000-000000000000', :ea, 'authenticated', 'authenticated', :now, :now),
                               (:ub, '00000000-0000-0000-0000-000000000000', :eb, 'authenticated', 'authenticated', :now, :now)
                        """
                    ),
                    {
                        "ua": user_a,
                        "ea": f"rls-a-{user_a}@example.com",
                        "ub": user_b,
                        "eb": f"rls-b-{user_b}@example.com",
                        "now": now,
                    },
                )

            conn.execute(
                text(
                    """
                    INSERT INTO profiles (id, email, full_name, auth_provider, storage_used_bytes, signup_cycle_anchor, last_login_at, created_at, updated_at)
                    VALUES (:ua, :ea, 'RLS User A', 'google', 0, :now, :now, :now, :now),
                           (:ub, :eb, 'RLS User B', 'google', 0, :now, :now, :now, :now)
                    """
                ),
                {
                    "ua": user_a,
                    "ea": f"rls-a-{user_a}@example.com",
                    "ub": user_b,
                    "eb": f"rls-b-{user_b}@example.com",
                    "now": now,
                },
            )

            conn.execute(
                text(
                    """
                    INSERT INTO credit_wallets (id, user_id, wallet_type, balance, daily_allowance, cycle_started_at, next_reset_at, created_at, updated_at)
                    VALUES (:wa, :ua, 'video', 20, 20, :now, :next_reset, :now, :now),
                           (:wb, :ub, 'video', 20, 20, :now, :next_reset, :now, :now)
                    """
                ),
                {"wa": wallet_a, "ua": user_a, "wb": wallet_b, "ub": user_b, "now": now, "next_reset": next_reset},
            )

            conn.execute(
                text(
                    """
                    INSERT INTO projects (id, user_id, title, is_default, created_at, updated_at)
                    VALUES (:pa, :ua, 'Project A', true, :now, :now),
                           (:pb, :ub, 'Project B', true, :now, :now)
                    """
                ),
                {"pa": project_a, "ua": user_a, "pb": project_b, "ub": user_b, "now": now},
            )

            conn.execute(
                text(
                    """
                    INSERT INTO user_provider_tokens (id, user_id, provider, encrypted_token, created_at, updated_at)
                    VALUES (:ta, :ua, 'huggingface', 'enc_a', :now, :now),
                           (:tb, :ub, 'huggingface', 'enc_b', :now, :now)
                    """
                ),
                {"ta": uuid.uuid4(), "ua": user_a, "tb": uuid.uuid4(), "ub": user_b, "now": now},
            )

            # Switch to Supabase authenticated role as User A
            conn.execute(text("SET LOCAL ROLE authenticated"))
            conn.execute(
                text("SELECT set_config('request.jwt.claim.sub', :uid, true)"),
                {"uid": str(user_a)},
            )
            conn.execute(
                text("SELECT set_config('request.jwt.claim.role', 'authenticated', true)")
            )

            own_profiles = conn.execute(
                text("SELECT id FROM profiles WHERE id IN (:ua, :ub)"),
                {"ua": user_a, "ub": user_b},
            ).fetchall()
            assert [str(r[0]) for r in own_profiles] == [str(user_a)]

            visible_wallets = conn.execute(
                text("SELECT user_id FROM credit_wallets WHERE user_id IN (:ua, :ub)"),
                {"ua": user_a, "ub": user_b},
            ).fetchall()
            assert [str(r[0]) for r in visible_wallets] == [str(user_a)]

            visible_projects = conn.execute(
                text("SELECT user_id FROM projects WHERE user_id IN (:ua, :ub)"),
                {"ua": user_a, "ub": user_b},
            ).fetchall()
            assert [str(r[0]) for r in visible_projects] == [str(user_a)]

            visible_tokens = conn.execute(
                text("SELECT user_id FROM user_provider_tokens WHERE user_id IN (:ua, :ub)"),
                {"ua": user_a, "ub": user_b},
            ).fetchall()
            assert [str(r[0]) for r in visible_tokens] == [str(user_a)]

            # User A cannot update User B's profile or project
            updated = conn.execute(
                text("UPDATE projects SET title = 'Hacked' WHERE id = :pb"),
                {"pb": project_b},
            )
            assert updated.rowcount == 0
        finally:
            trans.rollback()
    engine.dispose()
