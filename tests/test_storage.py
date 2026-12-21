from app import create_app
from app.storage import storage_directory


def test_configured_upload_folder_is_used_for_resume_and_portfolio(tmp_path):
    upload_root = tmp_path / "persistent-uploads"
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "storage-test-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "UPLOAD_FOLDER": str(upload_root),
        "WTF_CSRF_ENABLED": False,
    })

    with app.app_context():
        resume_dir = storage_directory("resume")
        portfolio_dir = storage_directory("portfolio")

    assert resume_dir == upload_root / "resume_uploads"
    assert portfolio_dir == upload_root / "portfolio_uploads"
    assert resume_dir.is_dir()
    assert portfolio_dir.is_dir()


def test_storage_rejects_unknown_category(tmp_path):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "storage-test-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "UPLOAD_FOLDER": str(tmp_path),
        "WTF_CSRF_ENABLED": False,
    })

    with app.app_context():
        try:
            storage_directory("unknown")
        except ValueError as error:
            assert "Unsupported upload category" in str(error)
        else:
            raise AssertionError("Unknown storage category must be rejected.")
