from pathlib import Path

from flask import current_app


def storage_directory(category):
    """Return a category-specific directory inside the configured upload root."""
    if category not in {"resume", "portfolio"}:
        raise ValueError("Unsupported upload category.")

    root = Path(current_app.config["UPLOAD_FOLDER"]).expanduser()
    directory_name = "resume_uploads" if category == "resume" else "portfolio_uploads"
    path = root / directory_name
    path.mkdir(parents=True, exist_ok=True)
    return path
