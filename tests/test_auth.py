from app.extensions import db
from app.models import User


def test_register_creates_user_and_logs_them_in(client, app):
    response = client.post("/register", data={
        "full_name": "Test User",
        "email": "TEST@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    }, follow_redirects=True)

    assert response.status_code == 200
    assert "Привет, Test User!" in response.get_data(as_text=True)
    with app.app_context():
        user = db.session.query(User).filter_by(email="test@example.com").one()
        assert user.password_hash != "secure-pass-123"
        assert user.check_password("secure-pass-123")


def test_register_rejects_duplicate_email_case_insensitively(client, app):
    with app.app_context():
        user = User(email="taken@example.com")
        user.set_password("secure-pass-123")
        db.session.add(user)
        db.session.commit()

    response = client.post("/register", data={
        "email": "TAKEN@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    assert response.status_code == 400
    assert "уже зарегистрирован" in response.get_data(as_text=True)


def test_register_rejects_invalid_email(client):
    response = client.post("/register", data={
        "email": "not-an-email",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    assert response.status_code == 400
    assert "корректный email" in response.get_data(as_text=True)


def test_register_rejects_short_or_mismatched_password(client):
    response = client.post("/register", data={
        "email": "new@example.com",
        "password": "short",
        "password_confirm": "different",
    })
    body = response.get_data(as_text=True)
    assert response.status_code == 400
    assert "не менее 8 символов" in body
    assert "не совпадают" in body


def test_login_accepts_valid_credentials(client, app):
    with app.app_context():
        user = User(email="login@example.com")
        user.set_password("secure-pass-123")
        db.session.add(user)
        db.session.commit()

    response = client.post("/login", data={
        "email": "LOGIN@example.com",
        "password": "secure-pass-123",
    }, follow_redirects=True)

    assert response.status_code == 200
    assert "Личный кабинет" in response.get_data(as_text=True)


def test_login_rejects_invalid_password(client, app):
    with app.app_context():
        user = User(email="login@example.com")
        user.set_password("secure-pass-123")
        db.session.add(user)
        db.session.commit()

    response = client.post("/login", data={
        "email": "login@example.com",
        "password": "wrong-password",
    })
    assert response.status_code == 401
    assert "Неверный email или пароль" in response.get_data(as_text=True)


def test_dashboard_requires_authentication(client):
    response = client.get("/dashboard")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_logout_ends_session(client):
    client.post("/register", data={
        "email": "logout@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    response = client.post("/logout", follow_redirects=True)
    assert response.status_code == 200
    assert client.get("/dashboard").status_code == 302


def test_language_switch_persists_and_translates_auth_pages(client):
    russian = client.get("/login")
    assert 'lang="ru"' in russian.get_data(as_text=True)
    assert "Войти в ResuMake" in russian.get_data(as_text=True)

    switched = client.post(
        "/language/en",
        headers={"Referer": "http://localhost/login"},
        follow_redirects=True,
    )
    body = switched.get_data(as_text=True)
    assert switched.status_code == 200
    assert 'lang="en"' in body
    assert "Log in to ResuMake" in body
    assert "Welcome back" in body

    register = client.get("/register")
    register_body = register.get_data(as_text=True)
    assert 'lang="en"' in register_body
    assert "Create an account" in register_body


def test_language_switch_ignores_unsupported_locale(client):
    response = client.post("/language/fr", follow_redirects=True)
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'lang="ru"' in body

def test_auth_flash_messages_are_translated_to_english(client):
    client.post("/language/en")

    invalid_login = client.post("/login", data={
        "email": "missing@example.com",
        "password": "wrong-password",
    })
    login_body = invalid_login.get_data(as_text=True)
    assert invalid_login.status_code == 401
    assert "Invalid email or password." in login_body
    assert "Неверный email или пароль." not in login_body

    invalid_registration = client.post("/register", data={
        "email": "not-an-email",
        "password": "short",
        "password_confirm": "different",
    })
    registration_body = invalid_registration.get_data(as_text=True)
    assert invalid_registration.status_code == 400
    assert "Enter a valid email address." in registration_body
    assert "Password must be at least 8 characters long." in registration_body
    assert "Passwords do not match." in registration_body

def test_auth_flash_messages_are_translated_to_english(client):
    client.post("/language/en")

    invalid_login = client.post("/login", data={
        "email": "missing@example.com",
        "password": "wrong-password",
    })
    login_body = invalid_login.get_data(as_text=True)
    assert invalid_login.status_code == 401
    assert "Invalid email or password." in login_body
    assert "Неверный email или пароль." not in login_body

    invalid_registration = client.post("/register", data={
        "email": "not-an-email",
        "password": "short",
        "password_confirm": "different",
    })
    registration_body = invalid_registration.get_data(as_text=True)
    assert invalid_registration.status_code == 400
    assert "Enter a valid email address." in registration_body
    assert "Password must be at least 8 characters long." in registration_body
    assert "Passwords do not match." in registration_body



def test_forgot_password_page_is_available_and_linked_from_login(client):
    login = client.get("/login")
    assert login.status_code == 200
    assert "/forgot-password" in login.get_data(as_text=True)

    page = client.get("/forgot-password")
    body = page.get_data(as_text=True)
    assert page.status_code == 200
    assert "Восстановление пароля" in body
    assert 'name="email"' in body


def test_forgot_password_shows_generic_confirmation_without_sending_email(client, app):
    with app.app_context():
        user = User(email="recovery@example.com")
        user.set_password("secure-pass-123")
        db.session.add(user)
        db.session.commit()

    known = client.post("/forgot-password", data={"email": "recovery@example.com"}, follow_redirects=True)
    unknown = client.post("/forgot-password", data={"email": "unknown@example.com"}, follow_redirects=True)

    expected = "Если аккаунт с таким email существует, инструкция отправлена."
    assert known.status_code == 200
    assert unknown.status_code == 200
    assert expected in known.get_data(as_text=True)
    assert expected in unknown.get_data(as_text=True)


def test_forgot_password_page_is_translated_to_english(client):
    client.post("/language/en")
    response = client.get("/forgot-password")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'lang="en"' in body
    assert "Password recovery" in body
    assert "Send instructions" in body


def test_forgot_password_confirmation_is_translated_to_english(client):
    client.post("/language/en")
    response = client.post(
        "/forgot-password",
        data={"email": "someone@example.com"},
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "If an account with this email exists, recovery instructions have been sent." in body
