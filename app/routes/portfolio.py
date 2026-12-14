import re
from urllib.parse import urlparse

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from ..extensions import db
from ..models import Portfolio, PortfolioItem

portfolio_bp = Blueprint("portfolio", __name__)


def safe_url(value):
    value = (value or "").strip()
    if not value:
        return None
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return value


def normalize_slug(value):
    value = (value or "").strip().lower()
    value = re.sub(r"\\s+", "-", value)
    value = re.sub(r"[^a-z0-9-]", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    if not 3 <= len(value) <= 80:
        return None
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        return None
    return value


def get_or_create_portfolio():
    portfolio = db.session.scalar(
        select(Portfolio).where(Portfolio.user_id == current_user.id)
    )
    if portfolio is None:
        portfolio = Portfolio(user_id=current_user.id)
        db.session.add(portfolio)
        db.session.commit()
    return portfolio


def get_owned_portfolio_item_or_404(portfolio, item_id):
    item = db.session.scalar(
        select(PortfolioItem).where(
            PortfolioItem.id == item_id,
            PortfolioItem.portfolio_id == portfolio.id,
        )
    )
    if item is None:
        abort(404)
    return item


@portfolio_bp.get("/portfolio")
@login_required
def manage():
    portfolio = get_or_create_portfolio()
    return render_template("portfolio/manage.html", portfolio=portfolio)


@portfolio_bp.post("/portfolio/profile")
@login_required
def save_profile():
    portfolio = get_or_create_portfolio()
    full_name = request.form.get("full_name", "").strip()
    bio = request.form.get("bio", "").strip()
    slug = normalize_slug(request.form.get("slug"))
    if len(full_name) > 160:
        flash("Имя не должно превышать 160 символов.", "danger")
        return redirect(url_for("portfolio.manage"))
    if len(bio) > 3000:
        flash("Описание не должно превышать 3000 символов.", "danger")
        return redirect(url_for("portfolio.manage"))
    if slug is None:
        flash("Адрес должен содержать 3–80 символов: латинские буквы, цифры и дефисы.", "danger")
        return redirect(url_for("portfolio.manage"))

    duplicate = db.session.scalar(
        select(Portfolio.id).where(
            Portfolio.slug == slug,
            Portfolio.id != portfolio.id,
        )
    )
    if duplicate is not None:
        flash("Этот адрес портфолио уже занят.", "danger")
        return redirect(url_for("portfolio.manage"))

    links = {}
    for key in ("github", "linkedin", "website"):
        raw_value = request.form.get(key, "").strip()
        if raw_value and safe_url(raw_value) is None:
            flash(f"Для ссылки {key} укажи полный адрес, начинающийся с https:// или http://.", "danger")
            return redirect(url_for("portfolio.manage"))
        links[key] = safe_url(raw_value)

    current_user.full_name = full_name or None
    portfolio.bio = bio
    portfolio.slug = slug
    portfolio.social_links = links
    db.session.commit()
    flash("Данные портфолио сохранены.", "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/projects")
@login_required
def add_project():
    portfolio = get_or_create_portfolio()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    url = request.form.get("url", "").strip()
    if not title or len(title) > 160:
        flash("Название проекта обязательно и не должно превышать 160 символов.", "danger")
        return redirect(url_for("portfolio.manage"))
    if len(description) > 3000:
        flash("Описание проекта не должно превышать 3000 символов.", "danger")
        return redirect(url_for("portfolio.manage"))
    if url and safe_url(url) is None:
        flash("Ссылка на проект должна начинаться с https:// или http://.", "danger")
        return redirect(url_for("portfolio.manage"))

    item = PortfolioItem(
        portfolio_id=portfolio.id,
        title=title,
        description=description,
        url=safe_url(url),
        position=max((entry.position for entry in portfolio.items), default=-1) + 1,
    )
    db.session.add(item)
    db.session.commit()
    flash("Проект добавлен.", "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/projects/<int:item_id>/delete")
@login_required
def delete_project(item_id):
    portfolio = get_or_create_portfolio()
    item = get_owned_portfolio_item_or_404(portfolio, item_id)
    db.session.delete(item)
    db.session.commit()
    flash("Проект удалён.", "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/publish")
@login_required
def publish():
    portfolio = get_or_create_portfolio()
    if not portfolio.slug:
        flash("Сначала сохрани адрес портфолио.", "warning")
        return redirect(url_for("portfolio.manage"))
    portfolio.is_published = True
    db.session.commit()
    flash("Портфолио опубликовано.", "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/unpublish")
@login_required
def unpublish():
    portfolio = get_or_create_portfolio()
    portfolio.is_published = False
    db.session.commit()
    flash("Портфолио снято с публикации.", "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.get("/p/<string:slug>")
def public_portfolio(slug):
    portfolio = db.session.scalar(
        select(Portfolio).where(
            Portfolio.slug == slug,
            Portfolio.is_published.is_(True),
        )
    )
    if portfolio is None:
        abort(404)
    social_links = {
        key: safe_url((portfolio.social_links or {}).get(key))
        for key in ("github", "linkedin", "website")
    }
    return render_template(
        "portfolio/public.html",
        portfolio=portfolio,
        social_links=social_links,
    )
