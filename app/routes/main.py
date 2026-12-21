from datetime import timedelta, timezone

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from ..extensions import db
from ..models import Resume, Subscription, utcnow

main_bp = Blueprint("main", __name__)


def get_current_plan(user_id):
    """Return the currently active paid plan, or Free."""
    now = utcnow()
    subscriptions = db.session.scalars(
        select(Subscription)
        .where(
            Subscription.user_id == user_id,
            Subscription.plan.in_(("premium", "one")),
            Subscription.status == "active",
        )
        .order_by(Subscription.starts_at.desc(), Subscription.id.desc())
    ).all()

    for subscription in subscriptions:
        starts_at = subscription.starts_at
        ends_at = subscription.ends_at
        if starts_at is None or ends_at is None:
            continue
        if starts_at.tzinfo is None:
            starts_at = starts_at.replace(tzinfo=timezone.utc)
        if ends_at.tzinfo is None:
            ends_at = ends_at.replace(tzinfo=timezone.utc)
        if starts_at <= now < ends_at:
            return subscription.plan
    return "free"


@main_bp.get("/")
def index():
    return render_template("index.html")


def get_primary_resume_id(user_id):
    """The oldest resume remains the account's primary resume on limited plans."""
    return db.session.scalar(
        select(Resume.id)
        .where(Resume.user_id == user_id)
        .order_by(Resume.created_at.asc(), Resume.id.asc())
        .limit(1)
    )


def is_resume_accessible(user_id, resume):
    """Premium unlocks every resume; Free and One unlock only the primary one."""
    if get_current_plan(user_id) == "premium":
        return True
    return resume.id == get_primary_resume_id(user_id)


@main_bp.get("/dashboard")
@login_required
def dashboard():
    resumes = db.session.scalars(
        select(Resume)
        .where(Resume.user_id == current_user.id)
        .order_by(Resume.updated_at.desc(), Resume.id.desc())
    ).all()
    return render_template(
        "dashboard.html",
        resumes=resumes,
        current_plan=get_current_plan(current_user.id),
        primary_resume_id=get_primary_resume_id(current_user.id),
    )


@main_bp.get("/subscription")
@login_required
def subscription():
    active_plan = get_current_plan(current_user.id)
    active_subscription = db.session.scalar(
        select(Subscription)
        .where(
            Subscription.user_id == current_user.id,
            Subscription.plan == active_plan,
            Subscription.status == "active",
        )
        .order_by(Subscription.starts_at.desc(), Subscription.id.desc())
    ) if active_plan != "free" else None
    return render_template(
        "subscription.html",
        active_plan=active_plan,
        active_subscription=active_subscription,
    )


@main_bp.post("/subscription/switch")
@login_required
def switch_subscription():
    requested_plan = request.form.get("plan", "").strip().lower()
    if requested_plan not in ("free", "one", "premium"):
        flash("Выбран неизвестный тариф.", "danger")
        return redirect(url_for("main.subscription"))

    now = utcnow()
    active_subscriptions = db.session.scalars(
        select(Subscription).where(
            Subscription.user_id == current_user.id,
            Subscription.status == "active",
        )
    ).all()
    for item in active_subscriptions:
        item.status = "cancelled"

    if requested_plan in ("one", "premium"):
        db.session.add(Subscription(
            user_id=current_user.id,
            plan=requested_plan,
            starts_at=now,
            ends_at=now + timedelta(days=30),
            status="active",
        ))
        plan_name = "One" if requested_plan == "one" else "Premium"
        flash(f"Включён тестовый тариф {plan_name} на 30 дней.", "success")
    else:
        flash("Переключено на тариф Free. Доступ к платным функциям отключён.", "success")

    db.session.commit()
    return redirect(url_for("main.subscription"))
