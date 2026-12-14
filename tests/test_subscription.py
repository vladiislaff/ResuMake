from datetime import timedelta, timezone

from app.extensions import db
from app.models import Subscription, User, utcnow


def register_and_login(client, email):
    response = client.post("/register", data={
        "email": email,
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    assert response.status_code == 302


def test_subscription_page_shows_free_for_new_user(client):
    register_and_login(client, "subscription-free@example.com")

    response = client.get("/subscription")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Текущий тариф" in body
    assert "Free" in body
    assert "Включить Premium" in body


def test_user_can_switch_from_free_to_premium(client, app):
    register_and_login(client, "subscription-premium@example.com")

    response = client.post("/subscription/switch", data={"plan": "premium"})

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/subscription")
    with app.app_context():
        subscription = db.session.query(Subscription).one()
        assert subscription.plan == "premium"
        assert subscription.status == "active"
        ends_at = subscription.ends_at
        if ends_at.tzinfo is None:
            ends_at = ends_at.replace(tzinfo=timezone.utc)
        assert ends_at > utcnow()
        assert ends_at <= utcnow() + timedelta(days=30, seconds=2)

    page = client.get("/subscription")
    assert "Premium" in page.get_data(as_text=True)
    assert "Текущий тариф" in page.get_data(as_text=True)


def test_user_can_switch_from_premium_back_to_free(client, app):
    register_and_login(client, "subscription-back-free@example.com")
    client.post("/subscription/switch", data={"plan": "premium"})

    response = client.post("/subscription/switch", data={"plan": "free"})

    assert response.status_code == 302
    with app.app_context():
        subscriptions = db.session.query(Subscription).all()
        assert len(subscriptions) == 1
        assert subscriptions[0].status == "cancelled"

    page = client.get("/subscription")
    assert "Бесплатный тариф" in page.get_data(as_text=True)


def test_subscription_switch_rejects_unknown_plan(client, app):
    register_and_login(client, "subscription-invalid@example.com")

    response = client.post("/subscription/switch", data={"plan": "enterprise"})

    assert response.status_code == 302
    with app.app_context():
        assert db.session.query(Subscription).count() == 0


def test_subscription_page_requires_authentication(client):
    response = client.get("/subscription")

    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_user_can_switch_to_one_and_see_its_features(client, app):
    register_and_login(client, "subscription-one@example.com")

    response = client.post("/subscription/switch", data={"plan": "one"})

    assert response.status_code == 302
    with app.app_context():
        subscription = db.session.query(Subscription).one()
        assert subscription.plan == "one"
        assert subscription.status == "active"
        ends_at = subscription.ends_at
        if ends_at.tzinfo is None:
            ends_at = ends_at.replace(tzinfo=timezone.utc)
        assert ends_at > utcnow()
        assert ends_at <= utcnow() + timedelta(days=30, seconds=2)

    page = client.get("/subscription").get_data(as_text=True)
    assert "Текущий тариф" in page
    assert "One" in page
    assert "179 ₽" in page
    assert "499 ₽" in page
