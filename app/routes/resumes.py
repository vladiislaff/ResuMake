from datetime import timezone
from urllib.parse import urlparse

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from ..extensions import db
from ..models import Resume, Section, Subscription, Template, utcnow

resumes_bp = Blueprint("resumes", __name__, url_prefix="/resumes")

# The functional requirements in section 5.3 include personal data as a section.
SECTION_TYPES = (
    "personal",
    "about",
    "experience",
    "education",
    "skills",
    "languages",
    "links",
)

DEFAULT_TEMPLATES = (
    {"name": "Современный", "preview_path": "previews/resume-modern.svg",
     "html_path": "resumes/templates/modern.html", "css_path": "css/resumes/templates.css",
     "is_premium": False},
    {"name": "Классический", "preview_path": "previews/resume-classic.svg",
     "html_path": "resumes/templates/classic.html", "css_path": "css/resumes/templates.css",
     "is_premium": False},
    {"name": "Минимализм", "preview_path": "previews/resume-minimal.svg",
     "html_path": "resumes/templates/minimal.html", "css_path": "css/resumes/templates.css",
     "is_premium": False},
    {"name": "Креативный", "preview_path": "previews/resume-creative.svg",
     "html_path": "resumes/templates/creative.html", "css_path": "css/resumes/templates.css",
     "is_premium": True},
    {"name": "Executive", "preview_path": "previews/resume-executive.svg",
     "html_path": "resumes/templates/executive.html", "css_path": "css/resumes/templates.css",
     "is_premium": True},
)

TEMPLATE_DESCRIPTIONS = {
    "Современный": "Аккуратная структура с заметным заголовком и удобной иерархией разделов.",
    "Классический": "Строгий одноколоночный формат для традиционного делового резюме.",
    "Минимализм": "Много свободного пространства и сдержанная типографика.",
    "Креативный": "Выразительная боковая колонка и цветовые акценты.",
    "Executive": "Сдержанный премиальный стиль для опытных специалистов.",
}


def ensure_default_templates():
    """Create missing built-in templates without overwriting admin changes."""
    existing = {item.name: item for item in db.session.scalars(select(Template)).all()}
    created = False
    for definition in DEFAULT_TEMPLATES:
        if definition["name"] not in existing:
            db.session.add(Template(**definition))
            created = True
    if created:
        db.session.commit()
    return db.session.scalars(
        select(Template).order_by(Template.is_premium.asc(), Template.id.asc())
    ).all()


def get_default_template():
    templates = ensure_default_templates()
    return next(item for item in templates if item.name == "Современный")


def has_active_premium_subscription(user_id, resume_id=None):
    subscriptions = db.session.scalars(
        select(Subscription).where(
            Subscription.user_id == user_id,
            Subscription.plan.in_(("premium", "one")),
            Subscription.status == "active",
        )
    ).all()
    now = utcnow()
    for subscription in subscriptions:
        start_date = subscription.starts_at
        end_date = subscription.ends_at
        if start_date is None or end_date is None:
            continue
        if start_date.tzinfo is None:
            start_date = start_date.replace(tzinfo=timezone.utc)
        if end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=timezone.utc)
        if start_date <= now < end_date:
            if subscription.plan == "premium":
                return True
            if subscription.plan == "one" and resume_id is not None:
                primary_resume_id = db.session.scalar(
                    select(Resume.id)
                    .where(Resume.user_id == user_id)
                    .order_by(Resume.created_at.asc(), Resume.id.asc())
                    .limit(1)
                )
                if primary_resume_id == resume_id:
                    return True
    return False


def safe_external_url(value):
    if not isinstance(value, str):
        return None
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return value.strip()


def get_owned_resume_or_404(resume_id):
    resume = db.session.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            Resume.user_id == current_user.id,
        )
    )
    if resume is None:
        abort(404)
    return resume


def get_resume_preview_data(resume):
    section_data = {item.section_type: item.content for item in resume.sections}
    personal = section_data.get("personal", {})
    raw_links = section_data.get("links", {})
    links = {
        key: safe_external_url(raw_links.get(key))
        for key in ("github", "linkedin", "website")
    }
    return {
        "section_data": section_data,
        "personal": personal,
        "about": section_data.get("about", {}),
        "experience": section_data.get("experience", {}),
        "education": section_data.get("education", {}),
        "skills": section_data.get("skills", {}),
        "languages": section_data.get("languages", {}),
        "links": links,
        "photo_url": safe_external_url(personal.get("photo")),
    }


@resumes_bp.get("/")
@login_required
def index():
    resumes = db.session.scalars(
        select(Resume).where(Resume.user_id == current_user.id)
        .order_by(Resume.updated_at.desc(), Resume.id.desc())
    ).all()
    return render_template("resumes/index.html", resumes=resumes)


@resumes_bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash("Название резюме не может быть пустым.", "danger")
            return render_template("resumes/form.html", resume=None, title=title), 400
        if len(title) > 160:
            flash("Название не должно превышать 160 символов.", "danger")
            return render_template("resumes/form.html", resume=None, title=title), 400

        default_template = get_default_template()
        resume = Resume(user_id=current_user.id, title=title, template_id=default_template.id)
        db.session.add(resume)
        db.session.commit()
        flash("Резюме создано.", "success")
        return redirect(url_for("resumes.show", resume_id=resume.id))
    return render_template("resumes/form.html", resume=None, title="")


@resumes_bp.get("/<int:resume_id>/editor")
@login_required
def editor(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    section_data = {item.section_type: item.content for item in resume.sections}
    return render_template("resumes/editor.html", resume=resume, section_data=section_data)


@resumes_bp.get("/<int:resume_id>/templates")
@login_required
def template_gallery(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    templates = ensure_default_templates()
    return render_template(
        "resumes/template_gallery.html",
        resume=resume,
        templates=templates,
        descriptions=TEMPLATE_DESCRIPTIONS,
        has_premium_access=has_active_premium_subscription(current_user.id, resume.id),
    )


@resumes_bp.post("/<int:resume_id>/templates/<int:template_id>")
@login_required
def select_template(resume_id, template_id):
    resume = get_owned_resume_or_404(resume_id)
    template = db.session.get(Template, template_id)
    if template is None:
        abort(404)
    if template.is_premium and not has_active_premium_subscription(current_user.id, resume.id):
        flash("Этот шаблон доступен только при активной Premium-подписке.", "warning")
        return redirect(url_for("resumes.template_gallery", resume_id=resume.id))

    resume.template_id = template.id
    resume.updated_at = utcnow()
    db.session.commit()
    flash(f"Шаблон «{template.name}» выбран.", "success")
    return redirect(url_for("resumes.preview", resume_id=resume.id))


@resumes_bp.get("/<int:resume_id>/preview")
@login_required
def preview(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    ensure_default_templates()
    requested_template_id = request.args.get("template_id", type=int)
    if requested_template_id is not None:
        template = db.session.get(Template, requested_template_id)
        if template is None:
            abort(404)
    else:
        template = resume.template or get_default_template()
        if template.is_premium and not has_active_premium_subscription(current_user.id, resume.id):
            flash("Срок доступа к Premium-шаблону закончился. Выбери бесплатный вариант.", "warning")
            return redirect(url_for("resumes.template_gallery", resume_id=resume.id))

    preview_data = get_resume_preview_data(resume)
    return render_template(
        "resumes/preview.html",
        resume=resume,
        template=template,
        has_premium_access=has_active_premium_subscription(current_user.id, resume.id),
        **preview_data,
    )


@resumes_bp.get("/<int:resume_id>")
@login_required
def show(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    return render_template("resumes/show.html", resume=resume)


@resumes_bp.route("/<int:resume_id>/sections/<string:section_type>", methods=["PUT"])
@login_required
def save_section(resume_id, section_type):
    """Create or replace the JSON content of one resume section."""
    resume = get_owned_resume_or_404(resume_id)
    if section_type not in SECTION_TYPES:
        return jsonify(error="Неизвестный тип секции."), 400

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), dict):
        return jsonify(error="Поле content должно содержать JSON-объект."), 400
    content = payload["content"]
    if section_type == "about":
        about_text = content.get("text", "")
        if not isinstance(about_text, str):
            return jsonify(error="Поле «О себе» должно быть текстом."), 400
        if len(about_text) > 1000:
            return jsonify(error="Раздел «О себе» не должен превышать 1000 символов."), 400

    section = db.session.scalar(
        select(Section).where(
            Section.resume_id == resume.id,
            Section.section_type == section_type,
        )
    )
    created = section is None
    if created:
        section = Section(
            resume_id=resume.id,
            section_type=section_type,
            position=SECTION_TYPES.index(section_type),
            content=content,
        )
        db.session.add(section)
    else:
        section.content = content

    resume.updated_at = utcnow()
    db.session.commit()
    return jsonify({
        "id": section.id,
        "section_type": section.section_type,
        "position": section.position,
        "content": section.content,
    }), 201 if created else 200


@resumes_bp.route("/<int:resume_id>/edit", methods=["GET", "POST"])
@login_required
def edit(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash("Название резюме не может быть пустым.", "danger")
            return render_template("resumes/form.html", resume=resume, title=title), 400
        if len(title) > 160:
            flash("Название не должно превышать 160 символов.", "danger")
            return render_template("resumes/form.html", resume=resume, title=title), 400
        resume.title = title
        db.session.commit()
        flash("Название резюме обновлено.", "success")
        return redirect(url_for("resumes.show", resume_id=resume.id))
    return render_template("resumes/form.html", resume=resume, title=resume.title)


@resumes_bp.post("/<int:resume_id>/delete")
@login_required
def delete(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    db.session.delete(resume)
    db.session.commit()
    flash("Резюме удалено.", "info")
    return redirect(url_for("resumes.index"))
