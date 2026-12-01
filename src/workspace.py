from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterable


def create_upload_workspace(base_data_dir: Path, uploaded_files: Iterable[object] | None = None) -> Path:
    """Copy bundled data into a temporary workspace and overlay uploaded CSV/PDF/ZIP files by basename."""
    temp_root = Path(tempfile.mkdtemp(prefix="deztrox_inputs_"))
    workspace = temp_root / "data"
    shutil.copytree(base_data_dir, workspace)
    if not uploaded_files:
        return workspace

    src_dir = workspace / "source_files"
    pdf_dir = workspace / "nagpur_branch_invoices"
    src_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir.mkdir(parents=True, exist_ok=True)

    def place_file(name: str, content: bytes) -> None:
        safe_name = PurePosixPath(name.replace("\\", "/")).name
        suffix = Path(safe_name).suffix.lower()
        if suffix not in {".csv", ".pdf"}:
            return
        if suffix == ".pdf" and safe_name.lower() != "coastal_bank_collections_nov2026.pdf":
            (pdf_dir / safe_name).write_bytes(content)
        else:
            (src_dir / safe_name).write_bytes(content)

    for uploaded in uploaded_files:
        name = str(getattr(uploaded, "name", "uploaded_file"))
        content = uploaded.getvalue() if hasattr(uploaded, "getvalue") else bytes(uploaded)
        if name.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(__import__("io").BytesIO(content)) as archive:
                    for member in archive.infolist():
                        if member.is_dir():
                            continue
                        # Ignore path components and only import supported finance input files.
                        member_name = PurePosixPath(member.filename.replace("\\", "/")).name
                        if Path(member_name).suffix.lower() in {".csv", ".pdf"}:
                            place_file(member_name, archive.read(member))
            except zipfile.BadZipFile:
                continue
        else:
            place_file(name, content)
    return workspace
