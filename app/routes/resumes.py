from datetime import timezone
from io import BytesIO
from pathlib import Path
import re
from uuid import uuid4
from urllib.parse import urlparse

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, send_from_directory, url_for
from flask_login import current_user, login_required
from sqlalchemy import select
from werkzeug.utils import secure_filename

from ..extensions import db
from ..i18n import get_locale, translate as _
from ..models import Export, Resume, Section, Subscription, Template, utcnow
from ..storage import storage_directory
from .main import get_current_plan, is_resume_accessible, get_primary_resume_id

resumes_bp = Blueprint("resumes", __name__, url_prefix="/resumes")
public_bp = Blueprint("public", __name__)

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

RESUME_IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}


def resume_upload_directory():
    return storage_directory("resume")


def save_resume_photo(file_storage):
    if file_storage is None or not file_storage.filename:
        return None, _("Выбери файл изображения.")
    safe_name = secure_filename(file_storage.filename)
    extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    expected_mimetype = RESUME_IMAGE_TYPES.get(extension)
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
    file_storage.save(resume_upload_directory() / filename)
    return filename, None


def delete_resume_photo(value):
    if not isinstance(value, str) or not value.startswith("upload:"):
        return
    filename = value.removeprefix("upload:")
    if not filename or Path(filename).name != filename or "\\" in filename:
        return
    # A copied or manually shared photo must remain until its last reference is gone.
    for section in db.session.scalars(select(Section)).all():
        if section.section_type == "personal" and (section.content or {}).get("photo") == value:
            return
    try:
        upload_dir = resume_upload_directory().resolve()
        target = (upload_dir / filename).resolve()
        if target.parent != upload_dir:
            return
        (upload_dir / filename).unlink(missing_ok=True)
    except OSError:
        current_app.logger.exception("Could not remove resume photo %s", filename)


def resume_photo_url(value):
    if isinstance(value, str) and value.startswith("upload:"):
        filename = value.removeprefix("upload:")
        if Path(filename).name == filename:
            return url_for("resumes.uploaded_photo", filename=filename)
        return None
    return safe_external_url(value)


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
    if not is_resume_accessible(current_user.id, resume):
        abort(403, description=_("Это резюме недоступно на текущем тарифе. Подключи Premium, чтобы снова получить к нему доступ."))
    return resume


def get_resume_preview_data(resume, public_only=False):
    visible_sections = [item for item in resume.sections if not public_only or item.is_public]
    section_data = {item.section_type: item.content for item in visible_sections}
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
        "photo_url": resume_photo_url(personal.get("photo")),
    }


def has_active_premium_plan(user_id):
    """Return whether the user has any active paid plan with Premium features."""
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
            return True
    return False


def normalize_resume_slug(value):
    """Normalize a user-provided public slug and reject unsafe characters."""
    value = (value or "").strip().lower()
    value = re.sub(r"\s+", "-", value)
    value = re.sub(r"[^a-z0-9-]", "-", value)
    value = re.sub(r"-{2,}", "-", value).strip("-")
    if not 3 <= len(value) <= 120 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value):
        return None
    return value


@public_bp.get("/r/<string:slug>")
def public_resume(slug):
    resume = db.session.scalar(
        select(Resume).where(
            Resume.slug == slug,
            Resume.status == "published",
        )
    )
    if resume is None or not is_resume_accessible(resume.user_id, resume):
        abort(404)

    template = resume.template or get_default_template()
    preview_data = get_resume_preview_data(resume, public_only=True)
    return render_template(
        "resumes/public_resume.html",
        resume=resume,
        template=template,
        **preview_data,
    )


@resumes_bp.get("/")
@login_required
def index():
    resumes = db.session.scalars(
        select(Resume).where(Resume.user_id == current_user.id)
        .order_by(Resume.updated_at.desc(), Resume.id.desc())
    ).all()
    return render_template(
        "resumes/index.html",
        resumes=resumes,
        current_plan=get_current_plan(current_user.id),
        primary_resume_id=get_primary_resume_id(current_user.id),
    )


@resumes_bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    current_plan = get_current_plan(current_user.id)
    existing_resume_id = db.session.scalar(
        select(Resume.id)
        .where(Resume.user_id == current_user.id)
        .limit(1)
    )
    if current_plan != "premium" and existing_resume_id is not None:
        flash(_("На тарифах Free и One доступно одно резюме. Для создания дополнительных резюме выбери Premium."), "warning")
        return redirect(url_for("main.subscription"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash(_("Название резюме не может быть пустым."), "danger")
            return render_template("resumes/form.html", resume=None, title=title), 400
        if len(title) > 160:
            flash(_("Название не должно превышать 160 символов."), "danger")
            return render_template("resumes/form.html", resume=None, title=title), 400

        default_template = get_default_template()
        resume = Resume(user_id=current_user.id, title=title, template_id=default_template.id)
        db.session.add(resume)
        db.session.commit()
        flash(_("Резюме создано."), "success")
        return redirect(url_for("resumes.show", resume_id=resume.id))
    return render_template("resumes/form.html", resume=None, title="")


@resumes_bp.post("/<int:resume_id>/copy")
@login_required
def copy_resume(resume_id):
    source = get_owned_resume_or_404(resume_id)

    if get_current_plan(current_user.id) != "premium":
        flash(_("Копирование резюме доступно на тарифе Premium."), "warning")
        return redirect(url_for("main.subscription"))

    title_suffix = " (копия)"
    title = f"{source.title[:160 - len(title_suffix)]}{title_suffix}"
    duplicate = Resume(
        user_id=current_user.id,
        title=title,
        template_id=source.template_id,
        status="draft",
        slug=None,
    )
    db.session.add(duplicate)
    db.session.flush()

    for source_section in source.sections:
        content = dict(source_section.content or {})
        if source_section.section_type == "personal":
            photo = content.get("photo")
            if isinstance(photo, str) and photo.startswith("upload:"):
                filename = photo.removeprefix("upload:")
                if Path(filename).name == filename:
                    source_path = resume_upload_directory() / filename
                    if source_path.is_file():
                        extension = source_path.suffix.lower()
                        copied_filename = f"{uuid4().hex}{extension}"
                        (resume_upload_directory() / copied_filename).write_bytes(
                            source_path.read_bytes()
                        )
                        content["photo"] = f"upload:{copied_filename}"

        db.session.add(Section(
            resume_id=duplicate.id,
            section_type=source_section.section_type,
            position=source_section.position,
            content=content,
            is_public=source_section.is_public,
        ))

    db.session.commit()
    flash(_("Копия резюме создана."), "success")
    return redirect(url_for("resumes.show", resume_id=duplicate.id))


@resumes_bp.get("/<int:resume_id>/editor")
@login_required
def editor(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    section_data = {item.section_type: item.content for item in resume.sections}
    return render_template(
        "resumes/editor.html",
        resume=resume,
        section_data=section_data,
        photo_url=resume_photo_url(section_data.get("personal", {}).get("photo")),
    )


@resumes_bp.get("/uploads/<path:filename>")
def uploaded_photo(filename):
    if Path(filename).name != filename:
        abort(404)
    return send_from_directory(resume_upload_directory(), filename)


@resumes_bp.post("/<int:resume_id>/photo")
@login_required
def update_resume_photo(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    section = db.session.scalar(
        select(Section).where(
            Section.resume_id == resume.id,
            Section.section_type == "personal",
        )
    )
    if section is None:
        section = Section(
            resume_id=resume.id,
            section_type="personal",
            position=SECTION_TYPES.index("personal"),
            content={},
        )
        db.session.add(section)

    content = dict(section.content or {})
    old_photo = content.get("photo")
    if request.form.get("remove") == "1":
        content["photo"] = ""
        section.content = content
        resume.updated_at = utcnow()
        db.session.commit()
        delete_resume_photo(old_photo)
        return jsonify(photo="", url="")

    filename, error = save_resume_photo(request.files.get("photo"))
    if error:
        return jsonify(error=_(error)), 400

    content["photo"] = f"upload:{filename}"
    section.content = content
    resume.updated_at = utcnow()
    db.session.commit()
    delete_resume_photo(old_photo)
    return jsonify(
        photo=content["photo"],
        url=url_for("resumes.uploaded_photo", filename=filename),
    )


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
        flash(_("Этот шаблон доступен только при активной Premium-подписке."), "warning")
        return redirect(url_for("resumes.template_gallery", resume_id=resume.id))

    resume.template_id = template.id
    resume.updated_at = utcnow()
    db.session.commit()
    flash(_("Шаблон «{name}» выбран.").format(name=_(template.name)), "success")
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
            flash(_("Срок доступа к Premium-шаблону закончился. Выбери бесплатный вариант."), "warning")
            return redirect(url_for("resumes.template_gallery", resume_id=resume.id))

    preview_data = get_resume_preview_data(resume)
    return render_template(
        "resumes/preview.html",
        resume=resume,
        template=template,
        has_premium_access=has_active_premium_subscription(current_user.id, resume.id),
        **preview_data,
    )


@resumes_bp.get("/<int:resume_id>/export/pdf")
@login_required
def export_pdf(resume_id):
    """Render the selected resume template as a downloadable PDF."""
    resume = get_owned_resume_or_404(resume_id)
    template = resume.template or get_default_template()

    has_premium_access = has_active_premium_subscription(current_user.id, resume.id)
    if template.is_premium and not has_premium_access:
        flash(_("Для экспорта из этого шаблона нужна активная Premium-подписка."), "warning")
        return redirect(url_for("resumes.template_gallery", resume_id=resume.id))

    try:
        from weasyprint import CSS, HTML
    except ImportError:
        current_app.logger.exception("WeasyPrint is not installed")
        abort(503, description="Экспорт PDF временно недоступен: WeasyPrint не установлен.")

    preview_data = get_resume_preview_data(resume)
    # Only locally uploaded photos are embedded into PDFs; external URLs are not fetched.
    photo_value = preview_data["personal"].get("photo")
    if isinstance(photo_value, str) and photo_value.startswith("upload:"):
        filename = photo_value.removeprefix("upload:")
        photo_path = resume_upload_directory() / filename
        preview_data["photo_url"] = photo_path.as_uri() if Path(filename).name == filename and photo_path.is_file() else None
    else:
        preview_data["photo_url"] = None
    resume_html = render_template(template.html_path, **preview_data)
    branding = "" if has_premium_access else (
        f'<div class="pdf-branding">{_("Создано в ResuMake")}</div>'
    )
    document = f"""<!doctype html>
<html lang="{get_locale()}">
<head><meta charset="utf-8"></head>
<body>{resume_html}{branding}</body>
</html>"""

    css_path = current_app.static_folder
    stylesheet = CSS(filename=f"{css_path}/{template.css_path}")
    pdf_overrides = CSS(string="""
        @page { size: A4; margin: 14mm 12mm 18mm; }
        body { background: #fff !important; }
        body * { visibility: visible !important; }
        .resume-sheet {
            max-width: none !important;
            min-height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            box-shadow: none !important;
        }
        /* WeasyPrint's CSS Grid support differs from browsers. Use a
           predictable flex layout for horizontal header/contact rows. */
        .resume-modern .resume-header,
        .resume-executive .resume-header {
            display: flex !important;
            flex-wrap: wrap !important;
            align-items: flex-start !important;
            gap: 14px 24px !important;
        }
        .resume-modern .resume-heading,
        .resume-executive .executive-header-main {
            flex: 1 1 65% !important;
            min-width: 0 !important;
        }
        .resume-modern .resume-contact,
        .resume-classic .resume-contact,
        .resume-minimal .resume-contact,
        .resume-executive .resume-contact {
            display: flex !important;
            flex-direction: row !important;
            flex-wrap: wrap !important;
            align-items: center !important;
            justify-content: flex-start !important;
            gap: 8px 18px !important;
            width: 100% !important;
        }
        .resume-modern .resume-contact > span,
        .resume-classic .resume-contact > span,
        .resume-minimal .resume-contact > span,
        .resume-executive .resume-contact > span {
            display: inline-block !important;
            width: auto !important;
            flex: 0 1 auto !important;
        }
        .pdf-branding {
            position: fixed;
            right: 0;
            bottom: -12mm;
            left: 0;
            color: #888;
            font: 8pt Arial, sans-serif;
            text-align: center;
        }
        .resume-section, .resume-entry { break-inside: avoid; }
    """)
    pdf_bytes = HTML(
        string=document,
        base_url=current_app.root_path,
    ).write_pdf(stylesheets=[stylesheet, pdf_overrides])

    export = Export(resume_id=resume.id, format="pdf")
    db.session.add(export)
    db.session.commit()

    full_name = preview_data["personal"].get("full_name") or resume.title
    safe_name = re.sub(r"[^\w.-]+", "_", str(full_name), flags=re.UNICODE).strip("._")
    if not safe_name:
        safe_name = f"resume_{resume.id}"
    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"{safe_name}_resume.pdf",
    )


@resumes_bp.get("/<int:resume_id>")
@login_required
def show(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    return render_template(
        "resumes/show.html",
        resume=resume,
        has_premium_plan=has_active_premium_plan(current_user.id),
    )


@resumes_bp.post("/<int:resume_id>/publish")
@login_required
def publish(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    requested_slug = request.form.get("slug", "").strip()

    if requested_slug and has_active_premium_plan(current_user.id):
        slug = normalize_resume_slug(requested_slug)
        if slug is None:
            flash(_("Адрес должен содержать 3–120 символов: латинские буквы, цифры и дефисы."), "danger")
            return redirect(url_for("resumes.show", resume_id=resume.id))

        duplicate = db.session.scalar(
            select(Resume.id).where(Resume.slug == slug, Resume.id != resume.id)
        )
        if duplicate is not None:
            flash(_("Этот публичный адрес уже занят. Выбери другой."), "danger")
            return redirect(url_for("resumes.show", resume_id=resume.id))
        resume.slug = slug
    elif requested_slug:
        # Free users may publish, but their custom slug is ignored.
        flash(_("Собственный адрес доступен только на тарифе Premium. Использован автоматический адрес."), "warning")

    if not resume.slug:
        resume.slug = f"resume-{resume.id}"

    resume.status = "published"
    resume.updated_at = utcnow()
    db.session.commit()
    flash(_("Резюме опубликовано. Теперь оно доступно по публичной ссылке."), "success")
    return redirect(url_for("resumes.show", resume_id=resume.id))


@resumes_bp.post("/<int:resume_id>/unpublish")
@login_required
def unpublish(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    resume.status = "draft"
    resume.updated_at = utcnow()
    db.session.commit()
    flash(_("Публикация снята. Публичная ссылка больше не открывается."), "success")
    return redirect(url_for("resumes.show", resume_id=resume.id))


@resumes_bp.post("/<int:resume_id>/visibility")
@login_required
def update_visibility(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    selected_types = set(request.form.getlist("public_sections"))
    valid_types = set(SECTION_TYPES)
    if not selected_types.issubset(valid_types):
        abort(400)

    for section in resume.sections:
        section.is_public = section.section_type in selected_types

    resume.updated_at = utcnow()
    db.session.commit()
    flash(_("Настройки видимости сохранены."), "success")
    return redirect(url_for("resumes.show", resume_id=resume.id))


@resumes_bp.route("/<int:resume_id>/sections/<string:section_type>", methods=["PUT"])
@login_required
def save_section(resume_id, section_type):
    """Create or replace the JSON content of one resume section."""
    resume = get_owned_resume_or_404(resume_id)
    if section_type not in SECTION_TYPES:
        return jsonify(error=_("Неизвестный тип секции.")), 400

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), dict):
        return jsonify(error=_("Поле content должно содержать JSON-объект.")), 400
    content = payload["content"]
    if section_type == "about":
        about_text = content.get("text", "")
        if not isinstance(about_text, str):
            return jsonify(error=_("Поле «О себе» должно быть текстом.")), 400
        if len(about_text) > 1000:
            return jsonify(error=_("Раздел «О себе» не должен превышать 1000 символов.")), 400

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
            flash(_("Название резюме не может быть пустым."), "danger")
            return render_template("resumes/form.html", resume=resume, title=title), 400
        if len(title) > 160:
            flash(_("Название не должно превышать 160 символов."), "danger")
            return render_template("resumes/form.html", resume=resume, title=title), 400
        resume.title = title
        db.session.commit()
        flash(_("Название резюме обновлено."), "success")
        return redirect(url_for("resumes.show", resume_id=resume.id))
    return render_template("resumes/form.html", resume=resume, title=resume.title)


@resumes_bp.post("/<int:resume_id>/delete")
@login_required
def delete(resume_id):
    resume = get_owned_resume_or_404(resume_id)
    photo_values = [
        (section.content or {}).get("photo")
        for section in resume.sections
        if section.section_type == "personal"
    ]
    db.session.delete(resume)
    db.session.commit()
    for photo_value in photo_values:
        delete_resume_photo(photo_value)
    flash(_("Резюме удалено."), "info")
    return redirect(url_for("resumes.index"))
