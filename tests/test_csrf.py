import re

from app import create_app
from app.extensions import db


def make_csrf_app():
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "csrf-test-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "WTF_CSRF_ENABLED": True,
    })
    with app.app_context():
        db.create_all()
    return app


def test_csrf_rejects_post_without_token():
    app = make_csrf_app()
    response = app.test_client().post("/language/en")

    assert response.status_code == 400

    with app.app_context():
        db.session.remove()
        db.drop_all()


def test_csrf_accepts_post_with_token():
    app = make_csrf_app()
    client = app.test_client()
    page = client.get("/login")
    assert page.status_code == 200

    match = re.search(
        rb'<meta name="csrf-token" content="([^"]+)"',
        page.data,
    )
    assert match is not None

    response = client.post(
        "/language/en",
        data={"csrf_token": match.group(1).decode()},
    )
    assert response.status_code == 302

    with app.app_context():
        db.session.remove()
        db.drop_all()
