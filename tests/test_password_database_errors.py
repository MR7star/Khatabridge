from sqlalchemy.exc import IntegrityError, SQLAlchemyError


def test_registration_rejects_password_lengths_outside_policy(client):
    short = client.post(
        "/auth/register",
        json={"login_identifier": "short@example.test", "password": "x" * 11},
    )
    long = client.post(
        "/auth/register",
        json={"login_identifier": "long@example.test", "password": "x" * 129},
    )

    assert short.status_code == 422
    assert long.status_code == 422


def test_registration_accepts_twelve_character_password(client):
    password = "abcdefghijkl"
    response = client.post(
        "/auth/register",
        json={"login_identifier": "twelve@example.test", "password": password},
    )

    assert response.status_code == 201
    assert "password" not in response.text
    assert "password_hash" not in response.text


def test_registration_rejects_whitespace_only_password(client):
    response = client.post(
        "/auth/register",
        json={"login_identifier": "spaces@example.test", "password": " " * 12},
    )

    assert response.status_code == 422


def test_unexpected_registration_integrity_error_is_generic_and_rolls_back(
    client, test_db_session_factory, monkeypatch
):
    session_class = test_db_session_factory.class_
    original_rollback = session_class.rollback
    rollback_calls = []

    def fail_commit(_session):
        raise IntegrityError(
            "INSERT INTO users ...",
            {},
            Exception("sensitive SQL, credential, and connection detail"),
        )

    def record_rollback(session):
        rollback_calls.append(True)
        return original_rollback(session)

    monkeypatch.setattr(session_class, "commit", fail_commit)
    monkeypatch.setattr(session_class, "rollback", record_rollback)
    response = client.post(
        "/auth/register",
        json={"login_identifier": "db-error@example.test", "password": "valid-password-12"},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected database error occurred"}
    assert "sensitive" not in response.text
    assert "credential" not in response.text
    assert "INSERT" not in response.text
    assert rollback_calls


def test_registration_commit_failure_is_generic_and_rolls_back(
    client, test_db_session_factory, monkeypatch
):
    session_class = test_db_session_factory.class_
    original_rollback = session_class.rollback
    rollback_calls = []

    def fail_commit(_session):
        raise SQLAlchemyError("private database connection string")

    def record_rollback(session):
        rollback_calls.append(True)
        return original_rollback(session)

    monkeypatch.setattr(session_class, "commit", fail_commit)
    monkeypatch.setattr(session_class, "rollback", record_rollback)
    response = client.post(
        "/auth/register",
        json={"login_identifier": "commit-error@example.test", "password": "valid-password-12"},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected database error occurred"}
    assert "private database" not in response.text
    assert rollback_calls


def test_transaction_commit_failure_is_generic_and_rolls_back(
    client, test_db_session_factory, monkeypatch
):
    business_response = client.post(
        "/businesses",
        json={
            "business_name": "Corner Shop",
            "owner_name": "Owner",
            "business_type": "Retail",
            "monthly_revenue": 1000,
        },
    )
    business_id = business_response.json()["business"]["id"]
    session_class = test_db_session_factory.class_
    original_rollback = session_class.rollback
    rollback_calls = []

    def fail_commit(_session):
        raise SQLAlchemyError("database password and private SQL details")

    def record_rollback(session):
        rollback_calls.append(True)
        return original_rollback(session)

    monkeypatch.setattr(session_class, "commit", fail_commit)
    monkeypatch.setattr(session_class, "rollback", record_rollback)
    response = client.post(
        f"/businesses/{business_id}/transactions",
        json={
            "transaction_date": "2026-01-02",
            "description": "Sale",
            "amount": 12.5,
            "transaction_type": "income",
        },
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "An unexpected database error occurred"}
    assert "database password" not in response.text
    assert rollback_calls
