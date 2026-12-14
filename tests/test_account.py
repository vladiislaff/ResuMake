from app.extensions import db
from app.models import User


def create_user(client, email="account@example.com", password="secure-pass-123"):
    client.post("/register", data={
        "email": email,
        "password": password,
        "password_confirm": password,
    })


def test_account_settings_requires_login(client):
    response = client.get("/account/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_update_account_name_and_email(client, app):
    create_user(client)
    response = client.post("/account/profile", data={
        "full_name": "New Name",
        "email": "new-email@example.com",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Данные аккаунта обновлены" in response.get_data(as_text=True)
    with app.app_context():
        user = db.session.query(User).filter_by(email="new-email@example.com").one()
        assert user.full_name == "New Name"


def test_update_password_requires_current_password(client, app):
    create_user(client)
    response = client.post("/account/password", data={
        "current_password": "wrong-password",
        "new_password": "new-secure-pass",
        "password_confirm": "new-secure-pass",
    }, follow_redirects=True)
    assert "Текущий пароль указан неверно" in response.get_data(as_text=True)
    with app.app_context():
        user = db.session.query(User).filter_by(email="account@example.com").one()
        assert user.check_password("secure-pass-123")
        assert not user.check_password("new-secure-pass")


def test_update_password_changes_password(client, app):
    create_user(client)
    response = client.post("/account/password", data={
        "current_password": "secure-pass-123",
        "new_password": "new-secure-pass",
        "password_confirm": "new-secure-pass",
    }, follow_redirects=True)
    assert "Пароль успешно изменён" in response.get_data(as_text=True)
    with app.app_context():
        user = db.session.query(User).filter_by(email="account@example.com").one()
        assert user.check_password("new-secure-pass")


def test_delete_account_requires_password_and_confirmation(client, app):
    create_user(client)
    response = client.post("/account/delete", data={
        "password": "secure-pass-123",
        "confirmation": "delete",
    }, follow_redirects=True)
    assert "Для подтверждения введи слово" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.query(User).filter_by(email="account@example.com").one_or_none()


def test_delete_account_removes_user_and_logs_out(client, app):
    create_user(client)
    response = client.post("/account/delete", data={
        "password": "secure-pass-123",
        "confirmation": "УДАЛИТЬ",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Аккаунт и связанные с ним данные удалены" in response.get_data(as_text=True)
    assert client.get("/dashboard").status_code == 302
    with app.app_context():
        assert db.session.query(User).filter_by(email="account@example.com").one_or_none() is None

def test_account_flash_messages_are_translated_to_english(client):
    create_user(client)
    client.post("/language/en")

    response = client.post("/account/password", data={
        "current_password": "wrong-password",
        "new_password": "new-secure-pass",
        "password_confirm": "new-secure-pass",
    }, follow_redirects=True)
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "The current password is incorrect." in body
    assert "Текущий пароль указан неверно." not in body
