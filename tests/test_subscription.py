from datetime import timedelta, timezone

from app.extensions import db
from app.models import Resume, Subscription, User, utcnow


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



def test_downgrade_locks_non_primary_resumes_and_premium_restores_access(client, app):
    register_and_login(client, "subscription-lock-resumes@example.com")
    client.post("/subscription/switch", data={"plan": "premium"})
    client.post("/resumes/new", data={"title": "Основное резюме"})

    with app.app_context():
        user = db.session.query(User).filter_by(
            email="subscription-lock-resumes@example.com"
        ).one()
        db.session.add(Subscription(
            user_id=user.id,
            plan="premium",
            starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30),
            status="active",
        ))
        db.session.commit()

    client.post("/resumes/new", data={"title": "Дополнительное резюме"})
    with app.app_context():
        resumes = db.session.query(Resume).order_by(Resume.id.asc()).all()
        assert len(resumes) == 2
        primary_id, extra_id = resumes[0].id, resumes[1].id
        extra = resumes[1]
        extra.slug = "locked-extra-resume"
        extra.status = "published"
        db.session.commit()

    client.post("/subscription/switch", data={"plan": "free"})

    # The primary resume remains fully available.
    assert client.get(f"/resumes/{primary_id}").status_code == 200
    assert client.get(f"/resumes/{primary_id}/editor").status_code == 200

    # Every account action on an additional resume is blocked server-side.
    blocked_requests = [
        ("get", f"/resumes/{extra_id}"),
        ("get", f"/resumes/{extra_id}/editor"),
        ("get", f"/resumes/{extra_id}/edit"),
        ("get", f"/resumes/{extra_id}/preview"),
        ("get", f"/resumes/{extra_id}/templates"),
        ("get", f"/resumes/{extra_id}/export/pdf"),
        ("post", f"/resumes/{extra_id}/publish"),
        ("post", f"/resumes/{extra_id}/unpublish"),
        ("post", f"/resumes/{extra_id}/visibility"),
        ("put", f"/resumes/{extra_id}/sections/about", {"json": {"content": {"text": "Изменение"}}}),
        ("post", f"/resumes/{extra_id}/photo"),
        ("post", f"/resumes/{extra_id}/copy"),
        ("post", f"/resumes/{extra_id}/delete"),
    ]
    for request_item in blocked_requests:
        method, url, *kwargs = request_item
        response = getattr(client, method)(url, **(kwargs[0] if kwargs else {}))
        assert response.status_code == 403, (method, url, response.status_code)

    # Previously published links for locked resumes are hidden too.
    assert client.get("/r/locked-extra-resume").status_code == 404

    page = client.get("/resumes/").get_data(as_text=True)
    assert "Недоступно на тарифе" in page
    assert "Дополнительное резюме" in page
    assert "Основное резюме" in page

    with app.app_context():
        assert db.session.query(Resume).count() == 2

    # Re-enabling Premium restores access without changing or deleting data.
    client.post("/subscription/switch", data={"plan": "premium"})
    assert client.get(f"/resumes/{extra_id}").status_code == 200
    assert client.get("/r/locked-extra-resume").status_code == 200
