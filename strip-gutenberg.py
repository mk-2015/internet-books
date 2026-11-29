#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path

START_MARKER_RE = re.compile(
    r"^\*{0,3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\r\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
END_MARKER_RE = re.compile(
    r"^\*{0,3}\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\r\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
TOP_NOTE_START_RE = re.compile(
    r"^\s*(?:Original\s+)?Transcriber'?s\s+Note:|^\s*Project\s+Gutenberg\s+Editor'?s\s+Note:",
    re.IGNORECASE,
)
TAIL_PG_LINE_RE = re.compile(
    r"^\s*(?:End of (?:the |this )?Project Gutenberg|THE FULL PROJECT GUTENBERG LICENSE)\b",
    re.IGNORECASE,
)
PDF_PG_PAGE_RE = re.compile(
    r"(?:\bSTART OF (?:THE|THIS) PROJECT GUTENBERG EBOOK\b|"
    r"\bEND OF (?:THE|THIS) PROJECT GUTENBERG EBOOK\b|"
    r"\bTHE FULL PROJECT GUTENBERG LICENSE\b|"
    r"\bProject Gutenberg License\b|"
    r"\bProject Gutenberg(?:'s)? trademark\b)",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_top_notes(text: str, max_scan_lines: int = 120) -> tuple[str, bool]:
    lines = text.splitlines(keepends=True)
    scan_limit = min(len(lines), max_scan_lines)
    changed = False
    kept_prefix: list[str] = []
    idx = 0

    while idx < scan_limit:
        if TOP_NOTE_START_RE.match(lines[idx]):
            changed = True
            idx += 1
            while idx < len(lines) and lines[idx].strip() != "":
                idx += 1
            while idx < len(lines) and lines[idx].strip() == "":
                idx += 1
            scan_limit = min(len(lines), max_scan_lines + (idx - len(kept_prefix)))
            continue
        kept_prefix.append(line := lines[idx])
        idx += 1

    if not changed:
        return text, False

    rest = "".join(lines[idx:])
    return ("".join(kept_prefix).lstrip("\r\n") + rest).strip() + "\n", True


def strip_txt_content(text: str, strip_notes: bool = True) -> tuple[str, bool]:
    changed = False

    start_match = START_MARKER_RE.search(text)
    if start_match:
        text = text[start_match.end():]
        changed = True

    end_match = END_MARKER_RE.search(text)
    if end_match:
        text = text[:end_match.start()]
        changed = True

    if strip_notes:
        text, notes_changed = strip_top_notes(text)
        if notes_changed:
            changed = True

    lines = text.splitlines()
    tail_changed = False
    while lines and lines[-1].strip() == "":
        lines.pop()

    for i in range(max(0, len(lines) - 25), len(lines)):
        if TAIL_PG_LINE_RE.match(lines[i]):
            lines = lines[:i]
            tail_changed = True
            break

    if tail_changed:
        changed = True
        text = "\n".join(lines).rstrip() + "\n"
    elif changed:
        text = text.strip() + "\n"

    return text, changed


def strip_pdf_with_pypdf(pdf_path: Path, dry_run: bool) -> tuple[bool, str]:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    removed_pages = 0

    for page in reader.pages:
        page_text = page.extract_text() or ""
        if PDF_PG_PAGE_RE.search(page_text):
            removed_pages += 1
        else:
            writer.add_page(page)

    if removed_pages == 0 or len(writer.pages) == 0:
        return False, f"no PG pages removed ({len(reader.pages)} pages total)"

    if not dry_run:
        with tempfile.NamedTemporaryFile(dir=pdf_path.parent, suffix=".pdf.tmp", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            with tmp_path.open("wb") as out:
                writer.write(out)
            tmp_path.replace(pdf_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    return True, f"removed {removed_pages} PG page(s), kept {len(writer.pages)}"


def strip_pdf_with_fitz(pdf_path: Path, dry_run: bool) -> tuple[bool, str]:
    import fitz  # PyMuPDF

    doc = fitz.open(str(pdf_path))
    keep_indices: list[int] = []
    removed_pages = 0

    for idx, page in enumerate(doc):
        page_text = page.get_text("text") or ""
        if PDF_PG_PAGE_RE.search(page_text):
            removed_pages += 1
        else:
            keep_indices.append(idx)

    if removed_pages == 0 or not keep_indices:
        doc.close()
        return False, f"no PG pages removed ({len(doc)} pages total)"

    if not dry_run:
        doc.select(keep_indices)
        with tempfile.NamedTemporaryFile(dir=pdf_path.parent, suffix=".pdf.tmp", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            doc.save(str(tmp_path), garbage=4, deflate=True)
            doc.close()
            tmp_path.replace(pdf_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    else:
        doc.close()

    return True, f"removed {removed_pages} PG page(s), kept {len(keep_indices)}"


def process_pdf(pdf_path: Path, dry_run: bool) -> tuple[bool, str]:
    try:
        return strip_pdf_with_pypdf(pdf_path, dry_run)
    except ImportError:
        pass

    try:
        return strip_pdf_with_fitz(pdf_path, dry_run)
    except ImportError:
        return False, "install pypdf or pymupdf (fitz) to inspect/strip PDF pages"


def resolve_manifest_path(raw_path: str, books_dir: Path) -> Path:
    p = Path(raw_path)
    if p.exists():
        return p
    candidate = books_dir.parent / raw_path
    if candidate.exists():
        return candidate
    return books_dir / raw_path


def update_manifest(manifest_path: Path, books_dir: Path) -> None:
    if not manifest_path.exists():
        return

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for book in manifest.get("books", []):
        formats = book.get("formats", {})
        for fmt in ("txt", "pdf"):
            entry = formats.get(fmt)
            if not entry or "path" not in entry:
                continue
            target = resolve_manifest_path(entry["path"], books_dir)
            if target.exists():
                entry["bytes"] = target.stat().st_size
                entry["sha256"] = sha256_file(target)

    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Strip Project Gutenberg markers/notes from TXT files and PG boilerplate pages from PDF files."
    )
    parser.add_argument("--books-dir", type=Path, default=Path("books"), help="Base books directory (default: books)")
    parser.add_argument("--no-notes", action="store_true", help="Keep leading transcriber/editor note blocks in TXT files")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files or manifest.json")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    txt_dir = args.books_dir / "txt"
    pdf_dir = args.books_dir / "pdf"
    manifest_path = args.books_dir / "manifest.json"

    txt_cleaned = 0
    pdf_cleaned = 0

    if txt_dir.exists():
        for txt_file in sorted(txt_dir.glob("*.txt")):
            raw = txt_file.read_text(encoding="utf-8", errors="replace")
            cleaned, changed = strip_txt_content(raw, strip_notes=not args.no_notes)
            if changed:
                txt_cleaned += 1
                if not args.dry_run:
                    txt_file.write_text(cleaned, encoding="utf-8")
                print(f"[TXT {'WOULD CLEAN' if args.dry_run else 'CLEANED'}] {txt_file.name}")
            else:
                print(f"[TXT SKIPPED] {txt_file.name}")

    if pdf_dir.exists():
        for pdf_file in sorted(pdf_dir.glob("*.pdf")):
            changed, info = process_pdf(pdf_file, dry_run=args.dry_run)
            if changed:
                pdf_cleaned += 1
                print(f"[PDF {'WOULD CLEAN' if args.dry_run else 'CLEANED'}] {pdf_file.name} ({info})")
            else:
                print(f"[PDF SKIPPED] {pdf_file.name} ({info})")

    if not args.dry_run:
        update_manifest(manifest_path, args.books_dir)
        print(f"\nDone: {txt_cleaned} TXT and {pdf_cleaned} PDF files cleaned; manifest updated.")
    else:
        print(f"\nDry run: {txt_cleaned} TXT and {pdf_cleaned} PDF files would be cleaned.")


if __name__ == "__main__":
    main()