"""Move legacy repository upload files to the configured external local storage."""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path

from app.config import settings
from app.database import SessionLocal
from app.models import Document


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", required=True)
    args = parser.parse_args()

    source_dir = Path(args.source_dir).resolve()
    target_dir = Path(settings.upload_dir).resolve()
    if source_dir == target_dir:
        raise SystemExit("Source and target upload directories are identical.")
    if not source_dir.exists():
        raise SystemExit(f"Legacy upload directory does not exist: {source_dir}")

    target_dir.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    copied: list[tuple[Path, Path]] = []
    changes: list[dict[str, str | int]] = []
    try:
        for document in db.query(Document).all():
            current_path = Path(document.file_path)
            try:
                current_path.resolve().relative_to(source_dir)
            except ValueError:
                continue
            if not current_path.exists():
                continue

            target_path = target_dir / document.stored_file_name
            if not target_path.exists():
                shutil.copy2(current_path, target_path)
                copied.append((current_path, target_path))
            document.file_path = str(target_path)
            changes.append(
                {
                    "document_id": document.document_id,
                    "from": str(current_path),
                    "to": str(target_path),
                }
            )

        db.commit()
    except Exception:
        db.rollback()
        for _, copied_path in copied:
            copied_path.unlink(missing_ok=True)
        raise
    finally:
        db.close()

    report_path = target_dir.parent / f"upload-migration-{datetime.now():%Y%m%d-%H%M%S}.json"
    report_path.write_text(json.dumps(changes, ensure_ascii=False, indent=2), encoding="utf-8")
    for legacy_path, _ in copied:
        legacy_path.unlink(missing_ok=True)
    print(f"Migrated {len(changes)} document paths.")
    print(f"Local upload directory: {target_dir}")
    print(f"Migration report: {report_path}")


if __name__ == "__main__":
    main()