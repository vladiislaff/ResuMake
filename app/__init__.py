import os
from urllib.parse import urlparse

from flask import Flask, redirect, request, session, url_for
from .config import Config
from .extensions import db, migrate, login_manager, bcrypt, csrf
from .i18n import SUPPORTED_LOCALES, get_locale, translate


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    if app.config.get("APP_ENV") == "production":
        if not app.config.get("SECRET_KEY"):
            raise RuntimeError("SECRET_KEY must be set when APP_ENV=production.")
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["REMEMBER_COOKIE_SECURE"] = True
        app.config["SESSION_COOKIE_HTTPONLY"] = True
        app.config["REMEMBER_COOKIE_HTTPONLY"] = True
        app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
        app.config["PREFERRED_URL_SCHEME"] = "https"

    database_uri = app.config.get("SQLALCHEMY_DATABASE_URI", "")
    if database_uri.startswith("postgres://"):
        database_uri = "postgresql+psycopg://" + database_uri[len("postgres://"):]
    elif database_uri.startswith("postgresql://"):
        database_uri = "postgresql+psycopg://" + database_uri[len("postgresql://"):]
    app.config["SQLALCHEMY_DATABASE_URI"] = database_uri

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Для доступа к этой странице необходимо войти."
    login_manager.login_message_category = "info"
    bcrypt.init_app(app)
    csrf.init_app(app)

    from . import models  # noqa: F401
    from .routes.main import main_bp
    from .routes.auth import auth_bp
    from .routes.resumes import public_bp, resumes_bp
    from .routes.portfolio import portfolio_bp
    from .routes.admin import admin_bp
    from .routes.account import account_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(resumes_bp)
    app.register_blueprint(public_bp)
    app.register_blueprint(portfolio_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(account_bp)

    @app.before_request
    def select_locale():
        if session.get("locale") not in SUPPORTED_LOCALES:
            session["locale"] = app.config.get("DEFAULT_LOCALE", "ru")

    @app.context_processor
    def inject_locale():
        locale = get_locale()
        return {
            "current_locale": locale,
            "_": lambda message: translate(message, locale),
        }

    @app.post("/language/<locale>")
    def set_language(locale):
        if locale in SUPPORTED_LOCALES:
            session["locale"] = locale
        referrer = request.referrer
        if referrer:
            parsed = urlparse(referrer)
            if parsed.netloc == request.host and parsed.scheme in ("http", "https"):
                return redirect(referrer)
        return redirect(url_for("main.index"))

    @login_manager.user_loader
    def load_user(user_id):
        from .models import User
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    return app
