#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MB


def slugify_title(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw.strip())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_.")
    if not cleaned:
        raise ValueError(f"Invalid slug/title: {raw!r}")
    return cleaned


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


def download_to(url: str, dest: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "inetdotlib-add-book/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
            written = 0
            while True:
                buf = resp.read(65536)
                if not buf:
                    break
                written += len(buf)
                if written > MAX_FILE_BYTES:
                    dest.unlink(missing_ok=True)
                    raise ValueError("File exceeds 100 MB limit")
                out.write(buf)
    except urllib.error.URLError as exc:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"Download failed: {exc}") from exc


def validate_content(path: Path, fmt: str) -> None:
    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"Downloaded/copied file is empty: {path}")
    if size > MAX_FILE_BYTES:
        raise ValueError(f"File exceeds 100 MB limit ({size} bytes): {path}")

    with path.open("rb") as f:
        head = f.read(512)

    lower_head = head.lstrip().lower()
    if lower_head.startswith(b"<!doctype html") or lower_head.startswith(b"<html"):
        raise ValueError(f"Refusing HTML page saved as .{fmt}: {path}")

    if fmt == "pdf" and not head.startswith(b"%PDF-"):
        raise ValueError(f"File does not have a %PDF- header: {path}")


def load_manifest(manifest_path: Path) -> dict:
    if not manifest_path.exists():
        return {"version": 1, "books": []}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"version": 1, "books": data}
    if not isinstance(data, dict) or not isinstance(data.get("books"), list):
        raise ValueError(f"Malformed manifest: {manifest_path}")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Add a .txt or .pdf book and update manifest.json")
    parser.add_argument("source", help="Local file path or HTTP/HTTPS URL")
    parser.add_argument("--fmt", required=True, choices=["txt", "pdf"], help="Book format")
    parser.add_argument("--slug", help="Target slug without extension (e.g., H-G-Wells--The-Time-Machine)")
    parser.add_argument("--title", help="Display title")
    parser.add_argument("--author", help="Author name")
    parser.add_argument(
        "--jurisdiction",
        default="US+NP",
        choices=["US+NP", "US", "NP", "OPEN", "REVIEW"],
        help="Public domain / license status across US and NP (default: US+NP)",
    )
    parser.add_argument("--source-label", default="", help="Origin tag (e.g., archive.org, gitenberg)")
    parser.add_argument("--books-dir", default="books", help="Base books directory (default: books)")
    args = parser.parse_args()

    books_dir = Path(args.books_dir)
    fmt_dir = books_dir / args.fmt
    fmt_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = books_dir / "manifest.json"

    slug = slugify_title(args.slug or Path(urllib.request.urlparse(args.source).path).stem)
    dest = fmt_dir / f"{slug}.{args.fmt}"

    if args.source.startswith(("http://", "https://")):
        download_to(args.source, dest)
    else:
        src_path = Path(args.source)
        if not src_path.is_file():
            print(f"Error: source file not found: {src_path}", file=sys.stderr)
            return 1
        data = src_path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            print("Error: file exceeds 100 MB limit", file=sys.stderr)
            return 1
        dest.write_bytes(data)

    try:
        validate_content(dest, args.fmt)
    except ValueError as exc:
        dest.unlink(missing_ok=True)
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    size_bytes = dest.stat().st_size
    digest = sha256_file(dest)

    manifest = load_manifest(manifest_path)
    books = manifest["books"]

    entry = next((b for b in books if b.get("slug") == slug), None)
    if entry is None:
        entry = {
            "slug": slug,
            "title": args.title or human_title(slug),
            "author": args.author or human_author(slug),
            "jurisdiction": args.jurisdiction,
            "source": args.source_label or ("url" if args.source.startswith("http") else "local"),
            "formats": {},
        }
        books.append(entry)
    else:
        if args.title:
            entry["title"] = args.title
        if args.author:
            entry["author"] = args.author
        if args.jurisdiction:
            entry["jurisdiction"] = args.jurisdiction
        if args.source_label:
            entry["source"] = args.source_label
        if not isinstance(entry.get("formats"), dict):
            entry["formats"] = {}

    entry["formats"][args.fmt] = {
        "path": f"{args.books_dir}/{args.fmt}/{slug}.{args.fmt}",
        "bytes": size_bytes,
        "sha256": digest,
    }

    books.sort(key=lambda b: (b.get("title", "").lower(), b.get("slug", "")))
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"Added {args.fmt.upper()} -> {dest} ({size_bytes} bytes, sha256={digest[:12]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())