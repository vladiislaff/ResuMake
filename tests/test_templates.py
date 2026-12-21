from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models import Resume, Subscription, Template, User


def register_user(client, email):
    client.post("/register", data={
        "email": email,
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })


def test_template_gallery_contains_five_templates(client, app):
    register_user(client, "templates@example.com")
    client.post("/resumes/new", data={"title": "Шаблоны"})

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        templates = db.session.query(Template).all()
        assert len(templates) == 5
        assert sum(item.is_premium for item in templates) == 2

    response = client.get(f"/resumes/{resume_id}/templates")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    for name in ("Современный", "Классический", "Минимализм", "Креативный", "Executive"):
        assert name in body


def test_free_user_cannot_select_premium_template(client, app):
    register_user(client, "free-template@example.com")
    client.post("/resumes/new", data={"title": "Free"})

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        original_template_id = resume.template_id
        premium_id = db.session.query(Template).filter_by(is_premium=True).first().id

    response = client.post(
        f"/resumes/{resume_id}/templates/{premium_id}",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "только при активной Premium-подписке" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Resume, resume_id).template_id == original_template_id


def test_active_premium_subscription_unlocks_premium_template(client, app):
    register_user(client, "premium-template@example.com")
    client.post("/resumes/new", data={"title": "Premium"})

    with app.app_context():
        user = db.session.query(User).filter_by(email="premium-template@example.com").one()
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        premium_id = db.session.query(Template).filter_by(is_premium=True).first().id
        now = datetime.now(timezone.utc)
        db.session.add(Subscription(
            user_id=user.id,
            plan="premium",
            starts_at=now,
            ends_at=now + timedelta(days=30),
            status="active",
        ))
        db.session.commit()

    response = client.post(f"/resumes/{resume_id}/templates/{premium_id}")
    assert response.status_code == 302
    assert f"/resumes/{resume_id}/preview" in response.headers["Location"]
    with app.app_context():
        assert db.session.get(Resume, resume_id).template_id == premium_id


def test_preview_renders_saved_resume_content(client, app):
    register_user(client, "preview@example.com")
    client.post("/resumes/new", data={"title": "Тестовое резюме"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    client.put(
        f"/resumes/{resume_id}/sections/personal",
        json={"content": {
            "full_name": "Иван Иванов",
            "desired_position": "Python-разработчик",
            "city": "Варшава",
        }},
    )
    client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": "Разрабатываю веб-приложения на Python."}},
    )

    response = client.get(f"/resumes/{resume_id}/preview")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Иван Иванов" in body
    assert "Python-разработчик" in body
    assert "Разрабатываю веб-приложения на Python." in body


def test_preview_can_show_premium_design_without_selecting_it(client, app):
    register_user(client, "premium-preview@example.com")
    client.post("/resumes/new", data={"title": "Просмотр Premium"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id
        premium_id = db.session.query(Template).filter_by(is_premium=True).first().id

    response = client.get(f"/resumes/{resume_id}/preview?template_id={premium_id}")
    assert response.status_code == 200
    assert "resume-creative" in response.get_data(as_text=True) or "resume-executive" in response.get_data(as_text=True)


def test_one_plan_unlocks_premium_templates_for_only_one_resume(client, app):
    register_user(client, "one-plan@example.com")
    client.post("/resumes/new", data={"title": "Первое резюме"})

    with app.app_context():
        user = db.session.query(User).filter_by(email="one-plan@example.com").one()
        user_id = user.id
        first_resume = db.session.query(Resume).filter_by(user_id=user_id).one()
        first_resume_id = first_resume.id
        now = datetime.now(timezone.utc)
        db.session.add(Subscription(
            user_id=user.id,
            plan="one",
            starts_at=now,
            ends_at=now + timedelta(days=30),
            status="active",
        ))
        db.session.commit()

    first_gallery = client.get(f"/resumes/{first_resume_id}/templates").get_data(as_text=True)
    assert "Нужен Premium" not in first_gallery

    # One includes Premium features for its single resume, but no second resume.
    second_response = client.post(
        "/resumes/new",
        data={"title": "Второе резюме"},
        follow_redirects=False,
    )
    assert second_response.status_code == 302
    assert "/subscription" in second_response.headers["Location"]

    with app.app_context():
        assert db.session.query(Resume).filter_by(user_id=user_id).count() == 1
