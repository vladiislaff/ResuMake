import re
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, logout_user
from sqlalchemy import func, select

from ..extensions import db
from ..models import Portfolio, User
from .portfolio import delete_image
from .resumes import delete_resume_photo

account_bp = Blueprint("account", __name__, url_prefix="/account")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


@account_bp.get("/")
@login_required
def settings():
    return render_template("account/settings.html")


@account_bp.post("/profile")
@login_required
def update_profile():
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()

    errors = []
    if not email or len(email) > 254 or not EMAIL_RE.fullmatch(email):
        errors.append("Укажи корректный email.")
    if len(full_name) > 160:
        errors.append("Имя не должно превышать 160 символов.")

    existing_user = db.session.scalar(
        select(User).where(
            func.lower(User.email) == email,
            User.id != current_user.id,
        )
    ) if email else None
    if existing_user:
        errors.append("Этот email уже используется другим аккаунтом.")

    if errors:
        for error in errors:
            flash(error, "danger")
        return redirect(url_for("account.settings"))

    current_user.full_name = full_name or None
    current_user.email = email
    db.session.commit()
    flash("Данные аккаунта обновлены.", "success")
    return redirect(url_for("account.settings"))


@account_bp.post("/password")
@login_required
def update_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    password_confirm = request.form.get("password_confirm", "")

    if not current_user.check_password(current_password):
        flash("Текущий пароль указан неверно.", "danger")
    elif len(new_password) < 8:
        flash("Новый пароль должен содержать не менее 8 символов.", "danger")
    elif new_password != password_confirm:
        flash("Новые пароли не совпадают.", "danger")
    elif current_password == new_password:
        flash("Новый пароль должен отличаться от текущего.", "warning")
    else:
        current_user.set_password(new_password)
        db.session.commit()
        flash("Пароль успешно изменён.", "success")

    return redirect(url_for("account.settings"))


@account_bp.post("/delete")
@login_required
def delete_account():
    password = request.form.get("password", "")
    confirmation = request.form.get("confirmation", "").strip()

    if not current_user.check_password(password):
        flash("Для удаления аккаунта введи правильный пароль.", "danger")
        return redirect(url_for("account.settings"))
    if confirmation != "УДАЛИТЬ":
        flash('Для подтверждения введи слово «УДАЛИТЬ».', "danger")
        return redirect(url_for("account.settings"))

    user = db.session.get(User, current_user.id)
    portfolio = db.session.scalar(
        select(Portfolio).where(Portfolio.user_id == user.id)
    )
    portfolio_filenames = []
    if portfolio:
        portfolio_filenames = [portfolio.avatar_path]
        portfolio_filenames.extend(item.image_path for item in portfolio.items)

    resume_photo_values = [
        (section.content or {}).get("photo")
        for resume in user.resumes
        for section in resume.sections
        if section.section_type == "personal"
    ]

    db.session.delete(user)
    db.session.commit()

    # Clean files only after the database cascade succeeds; helpers preserve shared files.
    for filename in portfolio_filenames:
        delete_image(filename)
    for photo_value in resume_photo_values:
        delete_resume_photo(photo_value)
    logout_user()
    flash("Аккаунт и связанные с ним данные удалены.", "info")
    return redirect(url_for("main.index"))
