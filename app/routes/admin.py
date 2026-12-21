from functools import wraps
from pathlib import PurePosixPath

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from ..extensions import db
from ..models import Portfolio, Resume, Template, User

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def valid_relative_path(value, suffixes):
    value = (value or "").strip().replace("\\", "/")
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or ".." in path.parts
        or not path.suffix
        or path.suffix.lower() not in suffixes
        or len(value) > 255
    ):
        return None
    return value


def validate_template_form():
    name = request.form.get("name", "").strip()
    preview_path = valid_relative_path(request.form.get("preview_path"), {".png", ".jpg", ".jpeg", ".webp", ".svg"})
    html_path = valid_relative_path(request.form.get("html_path"), {".html"})
    css_path = valid_relative_path(request.form.get("css_path"), {".css"})
    is_premium = request.form.get("is_premium") == "1"

    if not name or len(name) > 80:
        return None, "Название шаблона обязательно и не должно превышать 80 символов."
    if not preview_path or not html_path or not css_path:
        return None, "Укажи корректные относительные пути к превью, HTML и CSS."
    return {
        "name": name,
        "preview_path": preview_path,
        "html_path": html_path,
        "css_path": css_path,
        "is_premium": is_premium,
    }, None


@admin_bp.get("/")
@admin_required
def index():
    return render_template(
        "admin/index.html",
        users_count=db.session.scalar(select(db.func.count(User.id))) or 0,
        templates_count=db.session.scalar(select(db.func.count(Template.id))) or 0,
        published_resumes_count=db.session.scalar(
            select(db.func.count(Resume.id)).where(Resume.status == "published")
        ) or 0,
        published_portfolios_count=db.session.scalar(
            select(db.func.count(Portfolio.id)).where(Portfolio.is_published.is_(True))
        ) or 0,
    )


@admin_bp.get("/templates")
@admin_required
def templates():
    items = db.session.scalars(select(Template).order_by(Template.id.asc())).all()
    return render_template("admin/templates.html", templates=items)


@admin_bp.post("/templates")
@admin_required
def create_template():
    values, error = validate_template_form()
    if error:
        flash(error, "danger")
        return redirect(url_for("admin.templates"))
    if db.session.scalar(select(Template.id).where(Template.name == values["name"])):
        flash("Шаблон с таким названием уже существует.", "danger")
        return redirect(url_for("admin.templates"))

    db.session.add(Template(**values))
    db.session.commit()
    flash("Шаблон добавлен.", "success")
    return redirect(url_for("admin.templates"))


@admin_bp.post("/templates/<int:template_id>")
@admin_required
def update_template(template_id):
    template = db.session.get(Template, template_id)
    if template is None:
        abort(404)
    values, error = validate_template_form()
    if error:
        flash(error, "danger")
        return redirect(url_for("admin.templates"))
    duplicate = db.session.scalar(
        select(Template.id).where(
            Template.name == values["name"],
            Template.id != template.id,
        )
    )
    if duplicate:
        flash("Шаблон с таким названием уже существует.", "danger")
        return redirect(url_for("admin.templates"))

    for key, value in values.items():
        setattr(template, key, value)
    db.session.commit()
    flash("Изменения шаблона сохранены.", "success")
    return redirect(url_for("admin.templates"))


@admin_bp.post("/templates/<int:template_id>/delete")
@admin_required
def delete_template(template_id):
    template = db.session.get(Template, template_id)
    if template is None:
        abort(404)
    if template.resumes:
        flash(
            "Нельзя удалить шаблон, который используется в резюме. "
            "Сначала назначь этим резюме другой шаблон.",
            "danger",
        )
        return redirect(url_for("admin.templates"))

    db.session.delete(template)
    db.session.commit()
    flash("Шаблон удалён.", "success")
    return redirect(url_for("admin.templates"))


@admin_bp.get("/users")
@admin_required
def users():
    items = db.session.scalars(select(User).order_by(User.created_at.desc(), User.id.desc())).all()
    return render_template("admin/users.html", users=items)


@admin_bp.get("/users/<int:user_id>")
@admin_required
def user_detail(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    resumes = db.session.scalars(
        select(Resume).where(Resume.user_id == user.id).order_by(Resume.updated_at.desc())
    ).all()
    portfolio = db.session.scalar(select(Portfolio).where(Portfolio.user_id == user.id))
    return render_template(
        "admin/user_detail.html",
        user=user,
        resumes=resumes,
        portfolio=portfolio,
    )


@admin_bp.post("/resumes/<int:resume_id>/hide")
@admin_required
def hide_resume(resume_id):
    resume = db.session.get(Resume, resume_id)
    if resume is None:
        abort(404)
    resume.status = "draft"
    db.session.commit()
    flash("Публикация резюме снята. Данные не удалены.", "success")
    return redirect(url_for("admin.user_detail", user_id=resume.user_id))


@admin_bp.post("/portfolios/<int:portfolio_id>/hide")
@admin_required
def hide_portfolio(portfolio_id):
    portfolio = db.session.get(Portfolio, portfolio_id)
    if portfolio is None:
        abort(404)
    portfolio.is_published = False
    db.session.commit()
    flash("Портфолио скрыто. Данные не удалены.", "success")
    return redirect(url_for("admin.user_detail", user_id=portfolio.user_id))
