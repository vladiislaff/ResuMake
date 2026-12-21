import pytest

from app import create_app


def test_postgres_url_is_normalized_to_psycopg_driver():
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "SQLALCHEMY_DATABASE_URI": "postgres://user:pass@localhost:5432/resumake",
    })

    assert app.config["SQLALCHEMY_DATABASE_URI"] == (
        "postgresql+psycopg://user:pass@localhost:5432/resumake"
    )


def test_standard_postgresql_url_is_normalized_to_psycopg_driver():
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "SQLALCHEMY_DATABASE_URI": "postgresql://user:pass@localhost:5432/resumake",
    })

    assert app.config["SQLALCHEMY_DATABASE_URI"] == (
        "postgresql+psycopg://user:pass@localhost:5432/resumake"
    )


def test_production_requires_secret_key():
    with pytest.raises(RuntimeError, match="SECRET_KEY must be set"):
        create_app({
            "APP_ENV": "production",
            "SECRET_KEY": None,
        })


def test_production_enables_secure_session_cookies():
    app = create_app({
        "APP_ENV": "production",
        "SECRET_KEY": "production-test-secret",
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
    })

    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SECURE"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
