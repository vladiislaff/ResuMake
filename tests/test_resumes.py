import sys
from datetime import timedelta
from types import SimpleNamespace

from app.extensions import db
from app.models import Export, Resume, Subscription, User, utcnow


def create_user(email):
    user = User(email=email)
    user.set_password("secure-pass-123")
    db.session.add(user)
    db.session.commit()
    return user


def login(client, email):
    return client.post("/login", data={
        "email": email,
        "password": "secure-pass-123",
    })


def test_resume_list_requires_authentication(client):
    response = client.get("/resumes/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_user_can_create_resume(client, app):
    client.post("/register", data={
        "email": "creator@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    response = client.post("/resumes/new", data={"title": "Python-разработчик"})
    assert response.status_code == 302
    assert "/resumes/" in response.headers["Location"]

    with app.app_context():
        resume = db.session.query(Resume).one()
        assert resume.title == "Python-разработчик"
        assert resume.status == "draft"


def test_create_resume_rejects_empty_title(client):
    client.post("/register", data={
        "email": "empty@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    response = client.post("/resumes/new", data={"title": "   "})
    assert response.status_code == 400
    assert "не может быть пустым" in response.get_data(as_text=True)


def test_user_sees_only_own_resumes(client, app):
    client.post("/register", data={
        "email": "first@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Первое резюме"})
    client.post("/logout")

    with app.app_context():
        second = create_user("second@example.com")
        db.session.add(Resume(user_id=second.id, title="Чужое резюме"))
        db.session.commit()

    login(client, "first@example.com")
    response = client.get("/resumes/")
    body = response.get_data(as_text=True)
    assert "Первое резюме" in body
    assert "Чужое резюме" not in body


def test_user_can_rename_resume(client, app):
    client.post("/register", data={
        "email": "rename@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Старое название"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(f"/resumes/{resume_id}/edit", data={"title": "Новое название"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Resume, resume_id).title == "Новое название"


def test_user_can_delete_resume(client, app):
    client.post("/register", data={
        "email": "delete@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "На удаление"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(f"/resumes/{resume_id}/delete")
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Resume, resume_id) is None


def test_user_cannot_open_another_users_resume(client, app):
    client.post("/register", data={
        "email": "owner@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/logout")

    with app.app_context():
        other = create_user("other@example.com")
        resume = Resume(user_id=other.id, title="Приватное")
        db.session.add(resume)
        db.session.commit()
        resume_id = resume.id

    login(client, "owner@example.com")
    response = client.get(f"/resumes/{resume_id}")
    assert response.status_code == 404


def test_resume_edit_rejects_title_over_160_characters(client, app):
    client.post("/register", data={
        "email": "long@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Короткое"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(
        f"/resumes/{resume_id}/edit",
        data={"title": "x" * 161},
    )
    assert response.status_code == 400
    assert "160 символов" in response.get_data(as_text=True)



def test_user_can_create_and_update_resume_section(client, app):
    client.post("/register", data={
        "email": "sections@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме с разделами"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    create_response = client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": "Python-разработчик"}},
    )
    assert create_response.status_code == 201
    assert create_response.json["section_type"] == "about"
    assert create_response.json["content"] == {"text": "Python-разработчик"}

    update_response = client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": "Backend-разработчик"}},
    )
    assert update_response.status_code == 200
    assert update_response.json["content"] == {"text": "Backend-разработчик"}

    with app.app_context():
        from app.models import Section

        sections = db.session.query(Section).filter_by(resume_id=resume_id).all()
        assert len(sections) == 1
        assert sections[0].content == {"text": "Backend-разработчик"}


def test_section_save_rejects_unknown_type_and_non_object_content(client, app):
    client.post("/register", data={
        "email": "invalid-section@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка секций"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    unknown_type = client.put(
        f"/resumes/{resume_id}/sections/certifications",
        json={"content": {"full_name": "Иван Иванов"}},
    )
    assert unknown_type.status_code == 400

    invalid_content = client.put(
        f"/resumes/{resume_id}/sections/skills",
        json={"content": ["Python", "Flask"]},
    )
    assert invalid_content.status_code == 400


def test_user_cannot_save_section_to_another_users_resume(client, app):
    client.post("/register", data={
        "email": "section-owner@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/logout")

    with app.app_context():
        other = create_user("section-other@example.com")
        resume = Resume(user_id=other.id, title="Чужое резюме")
        db.session.add(resume)
        db.session.commit()
        resume_id = resume.id

    login(client, "section-owner@example.com")
    response = client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": "Не должно сохраниться"}},
    )
    assert response.status_code == 404



def test_user_can_open_resume_editor_and_save_personal_section(client, app):
    client.post("/register", data={
        "email": "editor@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме для редактора"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    editor_response = client.get(f"/resumes/{resume_id}/editor")
    assert editor_response.status_code == 200
    assert "Личные данные" in editor_response.get_data(as_text=True)
    assert "Опыт работы" in editor_response.get_data(as_text=True)

    save_response = client.put(
        f"/resumes/{resume_id}/sections/personal",
        json={"content": {
            "full_name": "Иван Иванов",
            "desired_position": "Python-разработчик",
            "city": "Варшава",
        }},
    )
    assert save_response.status_code == 201
    assert save_response.json["content"]["full_name"] == "Иван Иванов"

def test_section_save_preserves_experience_entry_order(client, app):
    client.post("/register", data={
        "email": "entry-order@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Опыт работы"})

    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    entries = [
        {"company": "Первая компания", "position": "Junior", "period": "2022–2023"},
        {"company": "Вторая компания", "position": "Middle", "period": "2023–2025"},
    ]
    response = client.put(
        f"/resumes/{resume_id}/sections/experience",
        json={"content": {"entries": entries}},
    )

    assert response.status_code == 201
    assert response.json["content"]["entries"] == entries

def test_about_section_rejects_text_over_1000_characters(client):
    client.post("/register", data={
        "email": "about-limit@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка лимита"})
    with client.application.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": "x" * 1001}},
    )

    assert response.status_code == 400
    assert "1000 символов" in response.json["error"]


def test_about_section_accepts_exactly_1000_characters(client):
    client.post("/register", data={
        "email": "about-limit-ok@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка допустимого лимита"})
    with client.application.app_context():
        resume_id = db.session.query(Resume).one().id

    text_value = "x" * 1000
    response = client.put(
        f"/resumes/{resume_id}/sections/about",
        json={"content": {"text": text_value}},
    )

    assert response.status_code == 201
    assert response.json["content"]["text"] == text_value




def install_fake_weasyprint(monkeypatch, captured):
    class FakeCSS:
        def __init__(self, filename=None, string=None):
            self.filename = filename
            self.string = string

    class FakeHTML:
        def __init__(self, string, base_url=None):
            captured["html"] = string
            captured["base_url"] = base_url

        def write_pdf(self, stylesheets):
            captured["stylesheets"] = stylesheets
            return b"%PDF-1.7 fake-pdf"

    monkeypatch.setitem(
        sys.modules,
        "weasyprint",
        SimpleNamespace(HTML=FakeHTML, CSS=FakeCSS),
    )


def test_free_user_can_export_pdf_with_branding(client, app, monkeypatch):
    client.post("/register", data={
        "email": "pdf-free@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме для PDF"})

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id

    client.put(
        f"/resumes/{resume_id}/sections/personal",
        json={"content": {"full_name": "Иван Иванов"}},
    )
    client.put(
        f"/resumes/{resume_id}/sections/skills",
        json={"content": {"items": ["Python", "Flask"]}},
    )

    captured = {}
    install_fake_weasyprint(monkeypatch, captured)
    response = client.get(f"/resumes/{resume_id}/export/pdf")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")
    assert "Создано в ResuMake" in captured["html"]
    assert "Иван Иванов" in captured["html"]
    assert "Python" in captured["html"]
    assert len(captured["stylesheets"]) == 2

    with app.app_context():
        export = db.session.query(Export).one()
        assert export.resume_id == resume_id
        assert export.format == "pdf"


def test_premium_pdf_export_has_no_branding(client, app, monkeypatch):
    client.post("/register", data={
        "email": "pdf-premium@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Premium PDF"})

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        db.session.add(Subscription(
            user_id=resume.user_id,
            plan="premium",
            starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30),
            status="active",
        ))
        db.session.commit()

    captured = {}
    install_fake_weasyprint(monkeypatch, captured)
    response = client.get(f"/resumes/{resume_id}/export/pdf")

    assert response.status_code == 200
    assert "Создано в ResuMake" not in captured["html"]
    with app.app_context():
        assert db.session.query(Export).count() == 1


def test_user_cannot_export_another_users_resume(client, app):
    client.post("/register", data={
        "email": "pdf-owner@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/logout")

    with app.app_context():
        other = create_user("pdf-other@example.com")
        resume = Resume(user_id=other.id, title="Чужое резюме")
        db.session.add(resume)
        db.session.commit()
        resume_id = resume.id

    login(client, "pdf-owner@example.com")
    response = client.get(f"/resumes/{resume_id}/export/pdf")

    assert response.status_code == 404



def test_user_can_publish_resume_and_public_page_shows_visible_sections(client, app):
    client.post("/register", data={
        "email": "publish@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Публичное резюме"})
    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        from app.models import Section
        db.session.add_all([
            Section(resume_id=resume_id, section_type="personal", position=0,
                    content={"full_name": "Иван Иванов", "email": "ivan@example.com"},
                    is_public=True),
            Section(resume_id=resume_id, section_type="about", position=1,
                    content={"text": "Открытое описание"}, is_public=False),
        ])
        db.session.commit()

    assert client.post(f"/resumes/{resume_id}/publish").status_code == 302
    with app.app_context():
        resume = db.session.get(Resume, resume_id)
        slug = resume.slug
        assert resume.status == "published"
        assert slug == f"resume-{resume_id}"

    response = client.get(f"/r/{slug}")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Иван Иванов" in body
    assert "ivan@example.com" in body
    assert "Открытое описание" not in body


def test_unpublishing_makes_public_resume_unavailable(client, app):
    client.post("/register", data={
        "email": "unpublish@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Скрываемое резюме"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    client.post(f"/resumes/{resume_id}/publish")
    with app.app_context():
        slug = db.session.get(Resume, resume_id).slug

    assert client.post(f"/resumes/{resume_id}/unpublish").status_code == 302
    assert client.get(f"/r/{slug}").status_code == 404


def test_free_user_cannot_choose_custom_public_slug(client, app):
    client.post("/register", data={
        "email": "slug-free@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Free resume"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    client.post(f"/resumes/{resume_id}/publish", data={"slug": "my-custom-resume"})
    with app.app_context():
        resume = db.session.get(Resume, resume_id)
        assert resume.slug == f"resume-{resume_id}"
        assert resume.status == "published"


def test_premium_user_can_set_custom_public_slug(client, app):
    client.post("/register", data={
        "email": "slug-premium@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Premium resume"})
    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        db.session.add(Subscription(
            user_id=resume.user_id, plan="premium", starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30), status="active",
        ))
        db.session.commit()

    assert client.post(
        f"/resumes/{resume_id}/publish", data={"slug": "ivan-ivanov"}
    ).status_code == 302
    with app.app_context():
        resume = db.session.get(Resume, resume_id)
        assert resume.slug == "ivan-ivanov"
        assert resume.status == "published"


def test_user_cannot_publish_another_users_resume(client, app):
    client.post("/register", data={
        "email": "publish-owner@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/logout")
    with app.app_context():
        other = create_user("publish-other@example.com")
        resume = Resume(user_id=other.id, title="Чужое резюме")
        db.session.add(resume)
        db.session.commit()
        resume_id = resume.id

    login(client, "publish-owner@example.com")
    assert client.post(f"/resumes/{resume_id}/publish").status_code == 404



def test_user_can_change_public_visibility_of_resume_sections(client, app):
    client.post("/register", data={
        "email": "visibility@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Видимость разделов"})
    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        from app.models import Section
        db.session.add_all([
            Section(resume_id=resume_id, section_type="personal", position=0,
                    content={"full_name": "Иван Иванов"}, is_public=True),
            Section(resume_id=resume_id, section_type="about", position=1,
                    content={"text": "Скрытый текст"}, is_public=True),
        ])
        db.session.commit()

    response = client.post(
        f"/resumes/{resume_id}/visibility",
        data={"public_sections": ["personal"]},
    )
    assert response.status_code == 302

    with app.app_context():
        from app.models import Section
        sections = {
            section.section_type: section.is_public
            for section in db.session.query(Section).filter_by(resume_id=resume_id).all()
        }
        assert sections == {"personal": True, "about": False}


def test_free_user_cannot_create_second_resume(client, app):
    client.post("/register", data={
        "email": "free-limit@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    first = client.post("/resumes/new", data={"title": "Первое резюме"})
    assert first.status_code == 302

    second = client.post("/resumes/new", data={"title": "Второе резюме"})
    assert second.status_code == 302
    assert second.headers["Location"].endswith("/subscription")
    with app.app_context():
        assert db.session.query(Resume).count() == 1


def test_one_user_cannot_create_second_resume(client, app):
    client.post("/register", data={
        "email": "one-limit@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Первое резюме"})
    with app.app_context():
        user = db.session.query(User).filter_by(email="one-limit@example.com").one()
        db.session.add(Subscription(
            user_id=user.id, plan="one", starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30), status="active",
        ))
        db.session.commit()

    second = client.post("/resumes/new", data={"title": "Второе резюме"})
    assert second.status_code == 302
    assert second.headers["Location"].endswith("/subscription")
    with app.app_context():
        assert db.session.query(Resume).count() == 1


def test_premium_user_can_create_multiple_resumes(client, app):
    client.post("/register", data={
        "email": "premium-limit@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Первое резюме"})
    with app.app_context():
        user = db.session.query(User).filter_by(email="premium-limit@example.com").one()
        db.session.add(Subscription(
            user_id=user.id, plan="premium", starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30), status="active",
        ))
        db.session.commit()

    second = client.post("/resumes/new", data={"title": "Второе резюме"})
    assert second.status_code == 302
    assert "/resumes/" in second.headers["Location"]
    with app.app_context():
        assert db.session.query(Resume).count() == 2


def test_one_plan_unlocks_premium_template_and_custom_slug(client, app):
    client.post("/register", data={
        "email": "one-features@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме One"})
    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        user_id = resume.user_id
        from app.models import Template
        premium_template = db.session.query(Template).filter_by(name="Креативный").one()
        template_id = premium_template.id
        db.session.add(Subscription(
            user_id=user_id, plan="one", starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30), status="active",
        ))
        db.session.commit()

    selected = client.post(f"/resumes/{resume_id}/templates/{template_id}")
    assert selected.status_code == 302
    assert selected.headers["Location"].endswith(f"/resumes/{resume_id}/preview")

    published = client.post(
        f"/resumes/{resume_id}/publish",
        data={"slug": "one-custom-address"},
    )
    assert published.status_code == 302
    with app.app_context():
        assert db.session.get(Resume, resume_id).slug == "one-custom-address"


def test_one_user_pdf_export_has_no_branding(client, app, monkeypatch):
    client.post("/register", data={
        "email": "pdf-one@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "One PDF"})

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        db.session.add(Subscription(
            user_id=resume.user_id,
            plan="one",
            starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30),
            status="active",
        ))
        db.session.commit()

    captured = {}
    install_fake_weasyprint(monkeypatch, captured)
    response = client.get(f"/resumes/{resume_id}/export/pdf")

    assert response.status_code == 200
    assert "Создано в ResuMake" not in captured["html"]


def test_user_can_upload_and_remove_resume_photo(client, app):
    from io import BytesIO
    from app.models import Section

    client.post("/register", data={
        "email": "resume-photo@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме с фотографией"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(
        f"/resumes/{resume_id}/photo",
        data={
            "photo": (
                BytesIO(b"\x89PNG\r\n\x1a\n" + b"test-image-data"),
                "portrait.png",
                "image/png",
            )
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert response.json["photo"].startswith("upload:")
    image_response = client.get(response.json["url"])
    assert image_response.status_code == 200
    assert image_response.data == b"\x89PNG\r\n\x1a\n" + b"test-image-data"

    preview = client.get(f"/resumes/{resume_id}/preview")
    assert preview.status_code == 200
    assert response.json["url"] in preview.get_data(as_text=True)

    with app.app_context():
        section = db.session.query(Section).filter_by(
            resume_id=resume_id, section_type="personal"
        ).one()
        assert section.content["photo"] == response.json["photo"]

    removed = client.post(f"/resumes/{resume_id}/photo", data={"remove": "1"})
    assert removed.status_code == 200
    assert removed.json == {"photo": "", "url": ""}
    with app.app_context():
        section = db.session.query(Section).filter_by(
            resume_id=resume_id, section_type="personal"
        ).one()
        assert section.content["photo"] == ""


def test_deleting_resume_removes_its_photo_file(client, app, tmp_path):
    from app.models import Section
    from app.storage import storage_directory

    client.post("/register", data={
        "email": "resume-delete-photo@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Резюме с фото"})
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        resume = db.session.query(Resume).one()
        resume_id = resume.id
        photo_dir = storage_directory("resume")
        photo_dir.mkdir(parents=True, exist_ok=True)
        photo_path = photo_dir / "delete-me.png"
        photo_path.write_bytes(b"test image")
        db.session.add(Section(
            resume_id=resume_id,
            section_type="personal",
            position=0,
            content={"photo": "upload:delete-me.png"},
        ))
        db.session.commit()

    response = client.post(f"/resumes/{resume_id}/delete")
    assert response.status_code == 302
    assert not photo_path.exists()


def test_deleting_resume_preserves_photo_referenced_by_another_resume(client, app, tmp_path):
    from app.models import Section
    from app.storage import storage_directory

    client.post("/register", data={
        "email": "resume-shared-photo@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Первое резюме"})
    app.config["UPLOAD_FOLDER"] = str(tmp_path)

    with app.app_context():
        user_id = db.session.query(Resume).one().user_id
        first = db.session.query(Resume).one()
        second = Resume(user_id=user_id, title="Второе резюме")
        db.session.add(second)
        db.session.flush()
        db.session.add_all([
            Section(resume_id=first.id, section_type="personal", position=0,
                    content={"photo": "upload:shared.png"}),
            Section(resume_id=second.id, section_type="personal", position=0,
                    content={"photo": "upload:shared.png"}),
        ])
        photo_dir = storage_directory("resume")
        photo_dir.mkdir(parents=True, exist_ok=True)
        photo_path = photo_dir / "shared.png"
        photo_path.write_bytes(b"shared image")
        first_id = first.id
        db.session.commit()

    response = client.post(f"/resumes/{first_id}/delete")
    assert response.status_code == 302
    assert photo_path.exists()


def test_resume_photo_upload_rejects_non_image_file(client):
    from io import BytesIO

    client.post("/register", data={
        "email": "resume-photo-invalid@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка фото"})
    with client.application.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(
        f"/resumes/{resume_id}/photo",
        data={"photo": (BytesIO(b"not-an-image"), "photo.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "PNG, JPG и WEBP" in response.json["error"]


def test_user_cannot_upload_photo_to_another_users_resume(client, app):
    from io import BytesIO

    client.post("/register", data={
        "email": "resume-photo-owner@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/logout")
    with app.app_context():
        other = create_user("resume-photo-other@example.com")
        resume = Resume(user_id=other.id, title="Чужое резюме")
        db.session.add(resume)
        db.session.commit()
        resume_id = resume.id

    login(client, "resume-photo-owner@example.com")
    response = client.post(
        f"/resumes/{resume_id}/photo",
        data={"photo": (BytesIO(b"\x89PNG\r\n\x1a\n" + b"test"), "photo.png", "image/png")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 404


def test_resume_editor_has_no_preview_action_and_preview_returns_to_resume_list(client):
    client.post("/register", data={
        "email": "resume-navigation@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Проверка навигации"})
    with client.application.app_context():
        resume_id = db.session.query(Resume).one().id

    editor = client.get(f"/resumes/{resume_id}/editor")
    assert editor.status_code == 200
    editor_html = editor.get_data(as_text=True)
    assert 'id="preview-resume"' not in editor_html
    assert 'id="personal-photo-file"' in editor_html
    assert "input.rows = 6" in editor_html

    preview = client.get(f"/resumes/{resume_id}/preview")
    assert preview.status_code == 200
    assert 'href="/resumes/"' in preview.get_data(as_text=True)


def test_premium_user_can_copy_resume_with_sections_as_unpublished_draft(client, app):
    from app.models import Section, Template

    client.post("/register", data={
        "email": "copy-resume@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Исходное резюме"})

    with app.app_context():
        source = db.session.query(Resume).one()
        source_id = source.id
        source_template_id = source.template_id
        user_id = source.user_id
        db.session.add(Subscription(
            user_id=user_id,
            plan="premium",
            starts_at=utcnow(),
            ends_at=utcnow() + timedelta(days=30),
            status="active",
        ))
        db.session.add_all([
            Section(
                resume_id=source_id,
                section_type="personal",
                position=0,
                content={"full_name": "Иван Иванов", "contacts": {"email": "ivan@example.com"}},
                is_public=True,
            ),
            Section(
                resume_id=source_id,
                section_type="about",
                position=1,
                content={"text": "Описание для копирования"},
                is_public=False,
            ),
        ])
        source.status = "published"
        source.slug = "source-resume"
        db.session.commit()

    response = client.post(f"/resumes/{source_id}/copy")
    assert response.status_code == 302
    assert "/resumes/" in response.headers["Location"]

    with app.app_context():
        resumes = db.session.query(Resume).order_by(Resume.id).all()
        assert len(resumes) == 2
        original, duplicate = resumes
        assert original.id == source_id
        assert duplicate.title == "Исходное резюме (копия)"
        assert duplicate.template_id == source_template_id
        assert duplicate.status == "draft"
        assert duplicate.slug is None
        assert duplicate.id != original.id

        copied_sections = db.session.query(Section).filter_by(
            resume_id=duplicate.id
        ).order_by(Section.position).all()
        assert [(item.section_type, item.position, item.is_public) for item in copied_sections] == [
            ("personal", 0, True),
            ("about", 1, False),
        ]
        assert copied_sections[0].content == {
            "full_name": "Иван Иванов",
            "contacts": {"email": "ivan@example.com"},
        }
        assert copied_sections[1].content == {"text": "Описание для копирования"}


def test_non_premium_user_cannot_copy_resume(client, app):
    client.post("/register", data={
        "email": "copy-free@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Free resume"})
    with app.app_context():
        resume_id = db.session.query(Resume).one().id

    response = client.post(f"/resumes/{resume_id}/copy")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/subscription")
    with app.app_context():
        assert db.session.query(Resume).count() == 1


def test_resume_copy_action_is_shown_and_translated_to_english(client):
    client.post("/register", data={
        "email": "copy-ui@example.com",
        "password": "secure-pass-123",
        "password_confirm": "secure-pass-123",
    })
    client.post("/resumes/new", data={"title": "Resume"})
    client.post("/language/en")
    response = client.get("/resumes/")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Copy" in body
    assert "/copy" in body
