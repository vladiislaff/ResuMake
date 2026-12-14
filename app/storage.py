from pathlib import Path

from flask import current_app


def storage_directory(category):
    """Return a category-specific directory inside the configured upload root."""
    if category not in {"resume", "portfolio"}:
        raise ValueError("Unsupported upload category.")

    root = Path(current_app.config["UPLOAD_FOLDER"]).expanduser()
    path = root / category
    path.mkdir(parents=True, exist_ok=True)
    return path
