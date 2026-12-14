from app.extensions import db
from app.models import User, Resume, Portfolio, Subscription

def test_home_page_returns_success(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "ResuMake" in response.get_data(as_text=True)

def test_user_password_is_hashed_and_verifiable(app):
    with app.app_context():
        user = User(email="test@example.com")
        user.set_password("correct-horse-battery")
        assert user.password_hash != "correct-horse-battery"
        assert user.check_password("correct-horse-battery")
        assert not user.check_password("wrong-password")

def test_user_can_have_one_portfolio(app):
    with app.app_context():
        user = User(email="portfolio@example.com")
        user.set_password("secure-password")
        db.session.add(user)
        db.session.commit()
        portfolio = Portfolio(user_id=user.id, bio="Test bio")
        db.session.add(portfolio)
        db.session.commit()
        assert user.portfolio.id == portfolio.id

def test_subscription_plan_accepts_one(app):
    with app.app_context():
        user = User(email="one@example.com")
        user.set_password("secure-password")
        db.session.add(user)
        db.session.flush()
        subscription = Subscription(user_id=user.id, plan="one")
        db.session.add(subscription)
        db.session.commit()
        assert subscription.plan == "one"


def test_language_switch_translates_homepage_and_persists(client):
    response = client.post(
        "/language/en",
        headers={"Referer": "http://localhost/"},
    )
    assert response.status_code == 302

    english = client.get("/")
    english_body = english.get_data(as_text=True)
    assert "Your next step starts here" in english_body
    assert "Everything you need in one place" in english_body
    assert "Твой следующий шаг начинается здесь" not in english_body

    # The selected locale is kept in the session on the next request.
    assert "Create a resume that" in english_body

    client.post("/language/ru", headers={"Referer": "http://localhost/"})
    russian = client.get("/").get_data(as_text=True)
    assert "Твой следующий шаг начинается здесь" in russian


def test_dashboard_displays_users_resumes_and_updated_date(client, app):
    client.post("/register", data={
        "email": "dashboard-resume@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме для кабинета"})

    with app.app_context():
        resume = db.session.query(Resume).filter_by(
            title="Резюме для кабинета"
        ).one()
        resume.updated_at = resume.updated_at.replace(year=2026, month=12, day=14)
        expected_date = resume.updated_at.strftime("%d.%m.%Y")
        db.session.commit()

    response = client.get("/dashboard")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Резюме для кабинета" in body
    assert expected_date in body
    assert "Последние резюме" in body
    assert "/resumes/" in body


def test_resume_list_displays_last_updated_date(client, app):
    client.post("/register", data={
        "email": "resume-updated-date@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка даты изменения"})

    with app.app_context():
        resume = db.session.query(Resume).filter_by(
            title="Проверка даты изменения"
        ).one()
        resume.created_at = resume.created_at.replace(year=2020, month=1, day=2)
        resume.updated_at = resume.updated_at.replace(year=2026, month=12, day=14)
        db.session.commit()

    response = client.get("/resumes/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Изменено:" in body
    assert "14.12.2026" in body
    assert "02.01.2020" not in body
