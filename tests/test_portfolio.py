from app.extensions import db
from app.models import Portfolio, PortfolioItem, User


def register_and_login(client, email):
    response = client.post("/register", data={
        "email": email,
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    assert response.status_code == 302


def save_profile(client, slug="test-user", **overrides):
    data = {
        "full_name": "Иван Иванов",
        "bio": "Python-разработчик",
        "slug": slug,
        "github": "https://github.com/ivan",
        "linkedin": "",
        "website": "",
    }
    data.update(overrides)
    return client.post("/portfolio/profile", data=data)


def test_portfolio_management_requires_authentication(client):
    response = client.get("/portfolio")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_user_can_save_portfolio_profile_and_social_links(client, app):
    register_and_login(client, "portfolio-profile@example.com")

    response = save_profile(client)

    assert response.status_code == 302
    with app.app_context():
        user = db.session.query(User).one()
        portfolio = db.session.query(Portfolio).one()
        assert user.full_name == "Иван Иванов"
        assert portfolio.bio == "Python-разработчик"
        assert portfolio.slug == "test-user"
        assert portfolio.social_links["github"] == "https://github.com/ivan"


def test_portfolio_rejects_invalid_slug_and_unsafe_social_url(client, app):
    register_and_login(client, "portfolio-invalid@example.com")

    response = save_profile(client, slug="неверный адрес")
    assert response.status_code == 302
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        assert portfolio.slug is None

    response = save_profile(client, slug="valid-slug", github="javascript:alert(1)")
    assert response.status_code == 302
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        assert portfolio.slug is None


def test_portfolio_slug_must_be_unique(client, app):
    register_and_login(client, "portfolio-first@example.com")
    save_profile(client, slug="same-slug")
    client.post("/logout")

    register_and_login(client, "portfolio-second@example.com")
    save_profile(client, slug="same-slug")
    with app.app_context():
        portfolios = db.session.query(Portfolio).order_by(Portfolio.user_id).all()
        assert portfolios[0].slug == "same-slug"
        assert portfolios[1].slug is None


def test_user_can_add_and_delete_portfolio_project(client, app):
    register_and_login(client, "portfolio-project@example.com")
    save_profile(client)

    response = client.post("/portfolio/projects", data={
        "title": "ResuMake",
        "description": "Сервис создания резюме",
        "url": "https://example.com/project",
    })
    assert response.status_code == 302

    with app.app_context():
        item = db.session.query(PortfolioItem).one()
        item_id = item.id
        assert item.title == "ResuMake"
        assert item.position == 0

    response = client.post(f"/portfolio/projects/{item_id}/delete")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.query(PortfolioItem).count() == 0


def test_user_cannot_delete_another_users_portfolio_project(client, app):
    register_and_login(client, "portfolio-owner@example.com")
    client.post("/logout")
    with app.app_context():
        other = User(email="portfolio-other@example.com")
        other.set_password("secure-pass-123")
        db.session.add(other)
        db.session.flush()
        portfolio = Portfolio(user_id=other.id, slug="other-user")
        db.session.add(portfolio)
        db.session.flush()
        item = PortfolioItem(portfolio_id=portfolio.id, title="Private project")
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_response = client.post("/login", data={
        "email": "portfolio-owner@example.com",
        "password": "secure-pass-123",
    })
    assert login_response.status_code == 302
    response = client.post(f"/portfolio/projects/{item_id}/delete")
    assert response.status_code == 404


def test_public_portfolio_is_hidden_until_published(client, app):
    register_and_login(client, "portfolio-public@example.com")
    save_profile(client, slug="public-profile")
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        portfolio_id = portfolio.id
        db.session.add(PortfolioItem(
            portfolio_id=portfolio_id,
            title="Первый проект",
            description="Описание проекта",
            url="https://example.com",
        ))
        db.session.commit()

    assert client.get("/p/public-profile").status_code == 404
    assert client.post("/portfolio/publish").status_code == 302

    response = client.get("/p/public-profile")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Иван Иванов" in body
    assert "Python-разработчик" in body
    assert "Первый проект" in body
    assert "https://example.com" in body


def test_unpublishing_hides_public_portfolio(client):
    register_and_login(client, "portfolio-unpublish@example.com")
    save_profile(client, slug="hidden-profile")
    client.post("/portfolio/publish")

    assert client.get("/p/hidden-profile").status_code == 200
    assert client.post("/portfolio/unpublish").status_code == 302
    assert client.get("/p/hidden-profile").status_code == 404


def test_public_portfolio_does_not_render_unsafe_social_links(client, app):
    register_and_login(client, "portfolio-safe@example.com")
    save_profile(client, slug="safe-profile")
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        portfolio.social_links = {"github": "javascript:alert(1)"}
        db.session.commit()
    client.post("/portfolio/publish")

    response = client.get("/p/safe-profile")
    assert response.status_code == 200
    assert "javascript:" not in response.get_data(as_text=True)


def test_user_can_upload_avatar_and_see_it_on_public_portfolio(client, app):
    from io import BytesIO

    register_and_login(client, "portfolio-avatar@example.com")
    response = client.post(
        "/portfolio/profile",
        data={
            "full_name": "Иван Иванов",
            "bio": "Обо мне",
            "slug": "avatar-user",
            "github": "",
            "linkedin": "",
            "website": "",
            "avatar": (BytesIO(b"\x89PNG\r\n\x1a\n" + b"fake-png-content"), "avatar.png", "image/png"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 302
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        filename = portfolio.avatar_path
        assert filename and filename.endswith(".png")

    client.post("/portfolio/publish")
    public_response = client.get("/p/avatar-user")
    assert public_response.status_code == 200
    assert b"/portfolio/uploads/" in public_response.data
    image_response = client.get(f"/portfolio/uploads/{filename}")
    assert image_response.status_code == 200
    assert image_response.data == b"\x89PNG\r\n\x1a\n" + b"fake-png-content"


def test_user_can_add_and_edit_project_with_image(client, app):
    from io import BytesIO

    register_and_login(client, "portfolio-edit-project@example.com")
    save_profile(client)
    response = client.post(
        "/portfolio/projects",
        data={
            "title": "Старый проект",
            "description": "Старое описание",
            "url": "",
            "image": (BytesIO(b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"project-image"), "project.webp", "image/webp"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 302
    with app.app_context():
        item = db.session.query(PortfolioItem).one()
        item_id = item.id
        old_image = item.image_path
        assert old_image.endswith(".webp")

    response = client.post(f"/portfolio/projects/{item_id}/edit", data={
        "title": "Обновлённый проект",
        "description": "Новое описание",
        "url": "https://example.com/new",
    })
    assert response.status_code == 302
    with app.app_context():
        item = db.session.get(PortfolioItem, item_id)
        assert item.title == "Обновлённый проект"
        assert item.description == "Новое описание"
        assert item.url == "https://example.com/new"
        assert item.image_path == old_image

    client.post("/portfolio/publish")
    response = client.get("/p/test-user")
    assert response.status_code == 200
    assert "Обновлённый проект" in response.get_data(as_text=True)


def test_portfolio_rejects_non_image_upload(client, app):
    from io import BytesIO

    register_and_login(client, "portfolio-invalid-image@example.com")
    response = client.post(
        "/portfolio/profile",
        data={
            "full_name": "Иван",
            "bio": "",
            "slug": "image-user",
            "github": "",
            "linkedin": "",
            "website": "",
            "avatar": (BytesIO(b"not-an-image"), "payload.txt", "text/plain"),
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 302
    with app.app_context():
        portfolio = db.session.query(Portfolio).one()
        assert portfolio.avatar_path is None


def test_portfolio_management_page_uses_collapsible_sections_and_compact_projects(client, app):
    register_and_login(client, "portfolio-compact@example.com")
    save_profile(client)
    client.post("/portfolio/projects", data={
        "title": "Компактный проект",
        "description": "Подробное описание, которое не должно занимать место в свернутом виде.",
        "url": "https://example.com",
    })

    response = client.get("/portfolio")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "<details" in body
    assert "Основная информация" in body
    assert "Проекты" in body
    assert "Редактировать" not in body
    assert "rm-project-edit-label" not in body
    assert "Сохранить изменения" in body
    assert "data-bs-toggle=\"dropdown\"" not in body
    assert "⋯" not in body
    assert "Удалить проект" in body
    assert "form=\"delete-project-" in body
    assert "1 проект" in body
    assert "Компактный проект" in body
