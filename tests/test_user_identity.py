import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.main import Base, Business, User


@pytest.fixture
def db_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'user_identity.db'}")
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_user_identity_and_business_ownership_relationship(db_session):
    user = User(
        login_identifier="owner@example.com",
        password_hash="argon2id$test-hash",
    )
    owned_business = Business(
        business_name="Owned Shop",
        owner_name="Owner Name",
        business_type="Retail",
        monthly_revenue=1000,
        owner=user,
    )
    legacy_business = Business(
        business_name="Legacy Shop",
        owner_name="Legacy Contact",
        business_type="Retail",
        monthly_revenue=500,
    )
    db_session.add_all([user, owned_business, legacy_business])
    db_session.commit()

    assert user.login_identifier == "owner@example.com"
    assert user.password_hash == "argon2id$test-hash"
    assert owned_business.owner_id == user.id
    assert owned_business.owner is user
    assert owned_business in user.businesses
    assert legacy_business.owner_id is None


def test_user_login_identifier_is_unique(db_session):
    db_session.add_all(
        [
            User(login_identifier="same@example.com", password_hash="hash-one"),
            User(login_identifier="same@example.com", password_hash="hash-two"),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()
