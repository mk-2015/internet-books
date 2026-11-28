#!/usr/bin/env python3
import hashlib
import json
import re
from pathlib import Path

TXT_DIR = Path("books/txt")
MANIFEST_PATH = Path("books/manifest.json")

START_RE = re.compile(
    r"^\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*{3}\s*$",
    re.IGNORECASE | re.MULTILINE,
)
END_RE = re.compile(
    r"^\*{3}\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*{3}\s*$",
    re.IGNORECASE | re.MULTILINE,
)

def strip_gutenberg(text: str) -> tuple[str, bool]:
    changed = False

    start_match = START_RE.search(text)
    if start_match:
        text = text[start_match.end():]
        changed = True

    end_match = END_RE.search(text)
    if end_match:
        text = text[:end_match.start()]
        changed = True

    if changed:
        text = text.strip() + "\n"

    return text, changed

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def main() -> None:
    updated_files = 0

    for txt_file in sorted(TXT_DIR.glob("*.txt")):
        raw = txt_file.read_text(encoding="utf-8", errors="replace")
        cleaned, changed = strip_gutenberg(raw)
        if changed:
            txt_file.write_text(cleaned, encoding="utf-8")
            updated_files += 1
            print(f"[CLEANED] {txt_file.name}")
        else:
            print(f"[SKIPPED] {txt_file.name} (no Gutenberg markers found)")

    if MANIFEST_PATH.exists():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        for book in manifest.get("books", []):
            txt_entry = book.get("formats", {}).get("txt")
            if txt_entry:
                p = Path(txt_entry["path"])
                if p.exists():
                    txt_entry["bytes"] = p.stat().st_size
                    txt_entry["sha256"] = sha256_file(p)
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"\nUpdated {MANIFEST_PATH} ({updated_files} files cleaned).")

if __name__ == "__main__":
    main()
