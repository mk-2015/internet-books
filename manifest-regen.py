#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
from pathlib import Path


def human_title(slug: str) -> str:
    parts = slug.split("--", 1)
    title_part = parts[1] if len(parts) == 2 else parts[0]
    return re.sub(r"[-_]+", " ", title_part).strip().title()


def human_author(slug: str) -> str:
    if "--" not in slug:
        return "Unknown"
    author_part = slug.split("--", 1)[0]
    return re.sub(r"[-_]+", " ", author_part).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def load_existing_map(manifest_path: Path) -> dict[str, dict]:
    if not manifest_path.exists():
        return {}
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    items = raw.get("books", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return {}
    return {item["slug"]: item for item in items if isinstance(item, dict) and "slug" in item}


def main() -> int:
    parser = argparse.ArgumentParser(description="Regenerate books/manifest.json from txt/ and pdf/ folders")
    parser.add_argument("--books-dir", default="books", help="Base books directory (default: books)")
    parser.add_argument(
        "--default-jurisdiction",
        default="US+NP",
        help="Fallback jurisdiction for newly discovered files (default: US+NP)",
    )
    args = parser.parse_args()

    books_dir = Path(args.books_dir)
    manifest_path = books_dir / "manifest.json"
    existing = load_existing_map(manifest_path)

    discovered: dict[str, dict[str, dict]] = {}

    for fmt in ("txt", "pdf"):
        fmt_dir = books_dir / fmt
        if not fmt_dir.is_dir():
            continue
        for file_path in sorted(fmt_dir.iterdir()):
            if not file_path.is_file() or file_path.suffix.lower() != f".{fmt}":
                continue
            slug = file_path.stem
            discovered.setdefault(slug, {})[fmt] = {
                "path": f"{args.books_dir}/{fmt}/{file_path.name}",
                "bytes": file_path.stat().st_size,
                "sha256": sha256_file(file_path),
            }

    merged_books = []
    for slug in sorted(discovered.keys(), key=lambda s: (human_title(s).lower(), s)):
        prev = existing.get(slug, {})
        merged_books.append({
            "slug": slug,
            "title": prev.get("title") or human_title(slug),
            "author": prev.get("author") or human_author(slug),
            "jurisdiction": prev.get("jurisdiction") or args.default_jurisdiction,
            "source": prev.get("source") or "local",
            "formats": discovered[slug],
        })

    out_obj = {
        "version": 1,
        "count": len(merged_books),
        "books": merged_books,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(out_obj, indent=2) + "\n", encoding="utf-8")

    print(f"Wrote {manifest_path} with {len(merged_books)} book entries.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())