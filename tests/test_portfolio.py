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
