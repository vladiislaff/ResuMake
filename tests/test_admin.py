from app.extensions import db
from app.models import Portfolio, Resume, Template, User


def register(client, email):
    response = client.post("/register", data={
        "email": email,
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    assert response.status_code == 302


def make_admin(client, app, email="admin@example.com"):
    # Ensure registration is performed as a logged-out visitor.
    client.post("/logout")
    register(client, email)
    with app.app_context():
        user = db.session.query(User).filter_by(email=email).one()
        user.role = "admin"
        db.session.commit()

    # Refresh the authenticated session after changing the role.
    client.post("/logout")
    response = client.post("/login", data={
        "email": email,
        "password": "secure-pass-123",
    })
    assert response.status_code == 302


def test_admin_pages_require_login_and_admin_role(client):
    response = client.get("/admin/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]

    register(client, "regular-user@example.com")
    assert client.get("/admin/").status_code == 403


def test_admin_can_create_and_update_template(client, app):
    make_admin(client, app)
    client.post("/resumes/new", data={"title": "Seed templates"})

    response = client.get("/admin/templates")
    assert response.status_code == 200
    assert "Современный" in response.get_data(as_text=True)

    response = client.post("/admin/templates", data={
        "name": "Авторский",
        "preview_path": "previews/custom.svg",
        "html_path": "resumes/templates/custom.html",
        "css_path": "css/resumes/custom.css",
        "is_premium": "1",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Шаблон добавлен" in response.get_data(as_text=True)

    with app.app_context():
        template = db.session.query(Template).filter_by(name="Авторский").one()
        template_id = template.id
        assert template.is_premium is True

    response = client.post(f"/admin/templates/{template_id}", data={
        "name": "Авторский обновлённый",
        "preview_path": "previews/custom.svg",
        "html_path": "resumes/templates/custom.html",
        "css_path": "css/resumes/custom.css",
    }, follow_redirects=True)
    assert response.status_code == 200
    with app.app_context():
        template = db.session.get(Template, template_id)
        assert template.name == "Авторский обновлённый"
        assert template.is_premium is False


def test_admin_rejects_unsafe_template_paths_and_duplicate_names(client, app):
    make_admin(client, app)
    client.post("/resumes/new", data={"title": "Seed templates"})

    response = client.post("/admin/templates", data={
        "name": "Unsafe",
        "preview_path": "../secret.svg",
        "html_path": "resumes/templates/unsafe.html",
        "css_path": "css/resumes/unsafe.css",
    }, follow_redirects=True)
    assert "корректные относительные пути" in response.get_data(as_text=True)

    response = client.post("/admin/templates", data={
        "name": "Современный",
        "preview_path": "previews/custom.svg",
        "html_path": "resumes/templates/custom.html",
        "css_path": "css/resumes/custom.css",
    }, follow_redirects=True)
    assert "уже существует" in response.get_data(as_text=True)


def test_admin_can_delete_unused_template(client, app):
    make_admin(client, app)
    with app.app_context():
        template = Template(
            name="Удаляемый",
            preview_path="previews/remove.svg",
            html_path="resumes/templates/remove.html",
            css_path="css/resumes/remove.css",
        )
        db.session.add(template)
        db.session.commit()
        template_id = template.id

    response = client.post(
        f"/admin/templates/{template_id}/delete",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Шаблон удалён." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Template, template_id) is None


def test_admin_cannot_delete_template_used_by_resume(client, app):
    make_admin(client, app)
    client.post("/resumes/new", data={"title": "Resume using template"})
    with app.app_context():
        resume = db.session.query(Resume).filter_by(title="Resume using template").one()
        template = db.session.get(Template, resume.template_id)
        assert template is not None
        template_id = template.id

    response = client.post(
        f"/admin/templates/{template_id}/delete",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Нельзя удалить шаблон" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Template, template_id) is not None


def test_admin_can_view_users_and_hide_published_content(client, app):
    register(client, "portfolio-owner@example.com")
    client.post("/resumes/new", data={"title": "Публичное резюме"})
    with app.app_context():
        owner = db.session.query(User).filter_by(email="portfolio-owner@example.com").one()
        resume = db.session.query(Resume).filter_by(user_id=owner.id).one()
        resume_id = resume.id
        owner_id = owner.id

    client.post(f"/resumes/{resume_id}/publish")
    client.post("/portfolio/profile", data={
        "full_name": "Владелец портфолио",
        "bio": "Публичная биография",
        "slug": "owner-portfolio",
        "github": "",
        "linkedin": "",
        "website": "",
    })
    client.post("/portfolio/publish")

    assert client.get(f"/r/resume-{resume_id}").status_code == 200
    assert client.get("/p/owner-portfolio").status_code == 200

    client.post("/logout")
    make_admin(client, app, "moderator@example.com")

    users_response = client.get("/admin/users")
    assert users_response.status_code == 200
    assert "portfolio-owner@example.com" in users_response.get_data(as_text=True)

    detail_response = client.get(f"/admin/users/{owner_id}")
    assert detail_response.status_code == 200
    assert "Публичное резюме" in detail_response.get_data(as_text=True)
    assert "owner-portfolio" in detail_response.get_data(as_text=True)

    with app.app_context():
        portfolio = db.session.query(Portfolio).filter_by(user_id=owner_id).one()
        portfolio_id = portfolio.id

    assert client.post(f"/admin/resumes/{resume_id}/hide").status_code == 302
    assert client.post(f"/admin/portfolios/{portfolio_id}/hide").status_code == 302
    assert client.get(f"/r/resume-{resume_id}").status_code == 404
    assert client.get("/p/owner-portfolio").status_code == 404

    with app.app_context():
        assert db.session.get(Resume, resume_id).status == "draft"
        assert db.session.get(Portfolio, portfolio_id).is_published is False


def test_admin_pages_are_translated_to_english(client, app):
    make_admin(client, app, "english-admin@example.com")
    client.post("/language/en")

    dashboard = client.get("/admin/")
    assert dashboard.status_code == 200
    dashboard_body = dashboard.get_data(as_text=True)
    assert "Admin panel" in dashboard_body
    assert "Service management" in dashboard_body
    assert "Manage templates" in dashboard_body
    assert "Административная панель" not in dashboard_body

    users = client.get("/admin/users")
    assert users.status_code == 200
    users_body = users.get_data(as_text=True)
    assert "Browse accounts and open their resumes and portfolios." in users_body
    assert "Пользователи" not in users_body

    templates = client.get("/admin/templates")
    assert templates.status_code == 200
    templates_body = templates.get_data(as_text=True)
    assert "Existing templates" in templates_body
    assert "Premium only" in templates_body
    assert "Управление шаблонами" not in templates_body

    with app.app_context():
        admin = db.session.query(User).filter_by(email="english-admin@example.com").one()
        admin_id = admin.id
    detail = client.get(f"/admin/users/{admin_id}")
    assert detail.status_code == 200
    detail_body = detail.get_data(as_text=True)
    assert "User details" in detail_body
    assert "This user has no resumes yet." in detail_body
