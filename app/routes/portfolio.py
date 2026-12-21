import re
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from flask import (
    Blueprint, abort, current_app, flash, redirect, render_template, request,
    send_from_directory, url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select
from werkzeug.utils import secure_filename

from ..extensions import db
from ..i18n import translate as _
from ..models import Portfolio, PortfolioItem
from ..storage import storage_directory

portfolio_bp = Blueprint("portfolio", __name__)

ALLOWED_IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}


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
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"[^a-z0-9-]", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    if not 3 <= len(value) <= 80:
        return None
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        return None
    return value


def upload_directory():
    return storage_directory("portfolio")


def save_image(file_storage):
    if file_storage is None or not file_storage.filename:
        return None, None
    safe_name = secure_filename(file_storage.filename)
    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    expected_mimetype = ALLOWED_IMAGE_TYPES.get(extension)
    if expected_mimetype is None or file_storage.mimetype != expected_mimetype:
        return None, _("Допустимы изображения PNG, JPG и WEBP.")
    signature = file_storage.stream.read(12)
    file_storage.stream.seek(0)
    valid_signature = (
        (extension == "png" and signature.startswith(b"\x89PNG\r\n\x1a\n"))
        or (extension in ("jpg", "jpeg") and signature.startswith(b"\xff\xd8\xff"))
        or (extension == "webp" and signature.startswith(b"RIFF") and signature[8:12] == b"WEBP")
    )
    if not valid_signature:
        return None, _("Файл не похож на изображение указанного формата.")
    filename = f"{uuid4().hex}.{extension}"
    file_storage.save(upload_directory() / filename)
    return filename, None


def delete_image(filename):
    if not filename:
        return
    safe_name = Path(filename).name
    if not safe_name or safe_name != filename or "\\" in filename:
        return
    # Do not remove an image while any portfolio record still references it.
    if db.session.scalar(select(Portfolio.id).where(Portfolio.avatar_path == safe_name)) is not None:
        return
    if db.session.scalar(select(PortfolioItem.id).where(PortfolioItem.image_path == safe_name)) is not None:
        return
    try:
        upload_dir = upload_directory().resolve()
        target = (upload_dir / safe_name).resolve()
        if target.parent != upload_dir:
            return
        (upload_dir / safe_name).unlink(missing_ok=True)
    except OSError:
        current_app.logger.exception("Could not remove portfolio image %s", safe_name)


def image_url(filename):
    return url_for("portfolio.uploaded_image", filename=filename) if filename else None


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


@portfolio_bp.get("/portfolio/uploads/<path:filename>")
def uploaded_image(filename):
    if Path(filename).name != filename:
        abort(404)
    return send_from_directory(upload_directory(), filename)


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
        flash(_("Имя не должно превышать 160 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if len(bio) > 3000:
        flash(_("Описание не должно превышать 3000 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if slug is None:
        flash(_("Адрес должен содержать 3–80 символов: латинские буквы, цифры и дефисы."), "danger")
        return redirect(url_for("portfolio.manage"))

    duplicate = db.session.scalar(
        select(Portfolio.id).where(
            Portfolio.slug == slug,
            Portfolio.id != portfolio.id,
        )
    )
    if duplicate is not None:
        flash(_("Этот адрес портфолио уже занят."), "danger")
        return redirect(url_for("portfolio.manage"))

    links = {}
    for key in ("github", "linkedin", "website"):
        raw_value = request.form.get(key, "").strip()
        if raw_value and safe_url(raw_value) is None:
            flash(_("Для ссылки {key} укажи полный адрес, начинающийся с https:// или http://.").format(key=key), "danger")
            return redirect(url_for("portfolio.manage"))
        links[key] = safe_url(raw_value)

    avatar_file = request.files.get("avatar")
    new_avatar, upload_error = save_image(avatar_file)
    if upload_error:
        flash(_(upload_error), "danger")
        return redirect(url_for("portfolio.manage"))

    current_user.full_name = full_name or None
    portfolio.bio = bio
    portfolio.slug = slug
    portfolio.social_links = links
    old_avatar = portfolio.avatar_path
    if request.form.get("remove_avatar") == "1":
        portfolio.avatar_path = None
    elif new_avatar:
        portfolio.avatar_path = new_avatar
    db.session.commit()
    if old_avatar and (request.form.get("remove_avatar") == "1" or new_avatar):
        delete_image(old_avatar)
    if request.form.get("remove_avatar") == "1":
        delete_image(new_avatar)
    flash(_("Данные портфолио сохранены."), "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/projects")
@login_required
def add_project():
    portfolio = get_or_create_portfolio()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    url = request.form.get("url", "").strip()
    if not title or len(title) > 160:
        flash(_("Название проекта обязательно и не должно превышать 160 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if len(description) > 3000:
        flash(_("Описание проекта не должно превышать 3000 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if url and safe_url(url) is None:
        flash(_("Ссылка на проект должна начинаться с https:// или http://."), "danger")
        return redirect(url_for("portfolio.manage"))
    image_file, upload_error = save_image(request.files.get("image"))
    if upload_error:
        flash(_(upload_error), "danger")
        return redirect(url_for("portfolio.manage"))

    item = PortfolioItem(
        portfolio_id=portfolio.id,
        title=title,
        description=description,
        url=safe_url(url),
        image_path=image_file,
        position=max((entry.position for entry in portfolio.items), default=-1) + 1,
    )
    db.session.add(item)
    db.session.commit()
    flash(_("Проект добавлен."), "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/projects/<int:item_id>/edit")
@login_required
def edit_project(item_id):
    portfolio = get_or_create_portfolio()
    item = get_owned_portfolio_item_or_404(portfolio, item_id)
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    url = request.form.get("url", "").strip()
    if not title or len(title) > 160:
        flash(_("Название проекта обязательно и не должно превышать 160 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if len(description) > 3000:
        flash(_("Описание проекта не должно превышать 3000 символов."), "danger")
        return redirect(url_for("portfolio.manage"))
    if url and safe_url(url) is None:
        flash(_("Ссылка на проект должна начинаться с https:// или http://."), "danger")
        return redirect(url_for("portfolio.manage"))
    new_image, upload_error = save_image(request.files.get("image"))
    if upload_error:
        flash(_(upload_error), "danger")
        return redirect(url_for("portfolio.manage"))

    item.title = title
    item.description = description
    item.url = safe_url(url)
    old_image = item.image_path
    if request.form.get("remove_image") == "1":
        item.image_path = None
    elif new_image:
        item.image_path = new_image
    db.session.commit()
    if old_image and (request.form.get("remove_image") == "1" or new_image):
        delete_image(old_image)
    if request.form.get("remove_image") == "1":
        delete_image(new_image)
    flash(_("Проект обновлён."), "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/projects/<int:item_id>/delete")
@login_required
def delete_project(item_id):
    portfolio = get_or_create_portfolio()
    item = get_owned_portfolio_item_or_404(portfolio, item_id)
    old_image = item.image_path
    db.session.delete(item)
    db.session.commit()
    delete_image(old_image)
    flash(_("Проект удалён."), "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/publish")
@login_required
def publish():
    portfolio = get_or_create_portfolio()
    if not portfolio.slug:
        flash(_("Сначала сохрани адрес портфолио."), "warning")
        return redirect(url_for("portfolio.manage"))
    portfolio.is_published = True
    db.session.commit()
    flash(_("Портфолио опубликовано."), "success")
    return redirect(url_for("portfolio.manage"))


@portfolio_bp.post("/portfolio/unpublish")
@login_required
def unpublish():
    portfolio = get_or_create_portfolio()
    portfolio.is_published = False
    db.session.commit()
    flash(_("Портфолио снято с публикации."), "success")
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
        avatar_url=image_url(portfolio.avatar_path),
        project_image_urls={item.id: image_url(item.image_path) for item in portfolio.items},
    )
