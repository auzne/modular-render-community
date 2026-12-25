#!/usr/bin/env python3
"""Generate per-user index shards (indexes/<user>.json) and merged index.json.

Pure Python standard library implementation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import posixpath
import sys
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
DEFAULT_FEED_ID = "modular_render_official"
DEFAULT_FEED_NAME = "Modular Render Community"
DEFAULT_FEED_DESCRIPTION = "Official community-contributed packs, models, props, animations, scenes, prefabs, shaders, LUTs, themes, skyboxes, and audio for Modular Render."
DEFAULT_HOMEPAGE_URL = "https://github.com/auzne/modular-render-community"
DEFAULT_GUIDELINES_URL = "https://github.com/auzne/modular-render-community/blob/master/COMMUNITY_GUIDELINES.md"
DEFAULT_RAW_BASE_URL = "https://raw.githubusercontent.com/auzne/modular-render-community"

NSFW_TRIGGER_TAGS = frozenset({"nsfw", "18+", "adult", "explicit"})

CATEGORY_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "packs": ("pack", (".mrpack", ".mranim")),
    "models": ("model", (".glb", ".gltf", ".vrm", ".fbx", ".pmx", ".pmd", ".dae")),
    "props": ("prop", (".glb", ".gltf", ".fbx", ".pmx", ".pmd", ".dae", ".mrprefab.json")),
    "animations": ("animation", (".bvh", ".vmd", ".vpd", ".mrpose.json", ".mranim")),
    "scenes": ("scene", (".mrender", ".mrprefab.json")),
    "prefabs": ("prefab", (".mrprefab.json",)),
    "shaders": ("shader", (".gdshader",)),
    "luts": ("lut", (".cube",)),
    "themes": ("theme", (".mrtheme.json",)),
    "skyboxes": ("skybox", (".hdr", ".exr")),
    "audio": ("audio", (".wav", ".ogg", ".mp3", ".flac", ".rhubarb.json")),
}

THUMBNAIL_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def match_primary_extension(filename: str, primary_exts: tuple[str, ...]) -> str | None:
    lower = filename.lower()
    # Sort longest first so compound extensions like .mrprefab.json match before .json.
    for ext in sorted(primary_exts, key=len, reverse=True):
        if lower.endswith(ext):
            return ext
    return None


def strip_extension(filename: str, ext: str) -> str:
    return filename[: len(filename) - len(ext)] if ext else filename


def slug_to_title(slug: str) -> str:
    cleaned = slug.replace("_", " ").replace("-", " ").strip()
    return " ".join(w.capitalize() for w in cleaned.split()) or slug


def read_sidecar_meta(asset_path: Path, stem: str) -> dict[str, Any]:
    candidates = [
        asset_path.parent / f"{asset_path.name}.meta.json",
        asset_path.parent / f"{stem}.meta.json",
    ]
    for cand in candidates:
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    return data
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
    return {}


def read_embedded_manifest(asset_path: Path, ext: str) -> dict[str, Any]:
    if ext not in (".mrpack", ".mranim"):
        return {}
    try:
        with zipfile.ZipFile(asset_path, "r") as zf:
            if "manifest.json" in zf.namelist():
                data = json.loads(zf.read("manifest.json").decode("utf-8-sig"))
                if isinstance(data, dict):
                    return data
    except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError, KeyError):
        pass
    return {}


def find_thumbnail(asset_path: Path, stem: str, user_root: Path, meta: dict[str, Any]) -> Path | None:
    explicit = meta.get("thumbnail")
    if isinstance(explicit, str) and explicit.strip():
        cand = (asset_path.parent / explicit.strip()).resolve()
        try:
            cand.relative_to(user_root.resolve())
        except ValueError:
            cand = None
        if cand is not None and cand.is_file() and cand.suffix.lower() in THUMBNAIL_EXTENSIONS:
            return cand

    for ext in THUMBNAIL_EXTENSIONS:
        cand = asset_path.parent / f"{stem}{ext}"
        if cand.is_file():
            return cand
    return None


def build_raw_url(raw_base_url: str, branch: str, rel_posix_path: str) -> str:
    encoded_branch = urllib.parse.quote(branch, safe="/")
    encoded_path = urllib.parse.quote(rel_posix_path, safe="/")
    return f"{raw_base_url.rstrip('/')}/{encoded_branch}/{encoded_path}"


def collect_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in values:
        if isinstance(item, str):
            trimmed = item.strip()
            if trimmed and trimmed.lower() not in seen:
                seen.add(trimmed.lower())
                out.append(trimmed)
    return out


def read_user_profile(user_root: Path, branch: str, raw_base_url: str, username: str) -> dict[str, Any]:
    profile_path = user_root / "profile.json"
    data: dict[str, Any] = {}
    if profile_path.is_file():
        try:
            parsed = json.loads(profile_path.read_text(encoding="utf-8-sig"))
            if isinstance(parsed, dict):
                data = parsed
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass

    avatar_url: str | None = None
    explicit_avatar = data.get("avatar")
    candidates: list[Path] = []
    if isinstance(explicit_avatar, str) and explicit_avatar.strip():
        cand = (user_root / explicit_avatar.strip()).resolve()
        try:
            cand.relative_to(user_root.resolve())
            candidates.append(cand)
        except ValueError:
            pass
    for ext in THUMBNAIL_EXTENSIONS:
        candidates.append(user_root / f"avatar{ext}")

    for cand in candidates:
        if cand.is_file() and cand.suffix.lower() in THUMBNAIL_EXTENSIONS:
            rel = posixpath.join("assets", username, cand.relative_to(user_root).as_posix())
            avatar_url = build_raw_url(raw_base_url, branch, rel)
            break

    display_name = data.get("display_name")
    bio = data.get("bio")
    homepage = data.get("homepage_url")
    return {
        "display_name": display_name.strip() if isinstance(display_name, str) and display_name.strip() else username,
        "bio": bio.strip() if isinstance(bio, str) and bio.strip() else None,
        "homepage_url": homepage.strip() if isinstance(homepage, str) and homepage.strip().startswith("https://") else None,
        "avatar_url": avatar_url,
    }


def infer_subcategory(file_path: Path, ext: str, category_name: str, meta: dict[str, Any]) -> str | None:
    explicit = meta.get("subcategory")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lower()

    if ext == ".mrprefab.json":
        try:
            doc = json.loads(file_path.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                kind = str(doc.get("kind", "")).strip().lower()
                if kind == "scenelayout":
                    return "furniture" if category_name == "prop" else "scene_layout"
                if kind == "shotpreset":
                    return "shot_preset"
                if kind == "characterposepreset":
                    return "pose_preset"
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    elif category_name == "prop":
        return "mesh"
    elif category_name == "theme":
        return "workspace_theme"

    return None


def infer_referenced_pack_ids(file_path: Path, ext: str) -> list[str]:
    """Inspect .mrender and .mrprefab.json files to auto-detect referenced pack_ids."""
    found: set[str] = set()

    def add_pack_from_anim_id(anim_id: Any) -> None:
        if isinstance(anim_id, str) and "/" in anim_id:
            prefix = anim_id.split("/", 1)[0].strip()
            if prefix:
                found.add(prefix)

    def walk_for_pack_refs(obj: Any) -> None:
        if isinstance(obj, dict):
            pid = obj.get("pack_id") or obj.get("PackId")
            if isinstance(pid, str) and pid.strip():
                found.add(pid.strip())
            add_pack_from_anim_id(obj.get("animation_id") or obj.get("AnimationId"))
            for v in obj.values():
                walk_for_pack_refs(v)
        elif isinstance(obj, list):
            for v in obj:
                walk_for_pack_refs(v)

    if ext == ".mrender":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                for cand in ("package_manifest.json", "project.json"):
                    if cand in zf.namelist():
                        data = json.loads(zf.read(cand).decode("utf-8-sig"))
                        if isinstance(data, dict):
                            for rp in data.get("referenced_packs", []) or []:
                                if isinstance(rp, dict) and isinstance(rp.get("pack_id"), str):
                                    found.add(rp["pack_id"].strip())
                                elif isinstance(rp, str) and rp.strip():
                                    found.add(rp.strip())
                            walk_for_pack_refs(data)
        except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError, KeyError):
            pass
    elif ext == ".mrprefab.json":
        try:
            data = json.loads(file_path.read_text(encoding="utf-8-sig"))
            walk_for_pack_refs(data)
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass

    return sorted(p for p in found if p)


def build_user_shard(
    assets_root: Path,
    username: str,
    branch: str,
    raw_base_url: str = DEFAULT_RAW_BASE_URL,
    timestamp: str | None = None,
    previous_shard: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = timestamp or utc_now_iso()
    user_root = assets_root / username
    items: list[dict[str, Any]] = []

    prev_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(previous_shard, dict):
        for prev_item in previous_shard.get("items", []) or []:
            if isinstance(prev_item, dict) and isinstance(prev_item.get("id"), str):
                prev_by_id[prev_item["id"]] = prev_item
    profile = read_user_profile(user_root, branch, raw_base_url, username) if user_root.is_dir() else {
        "display_name": username,
        "bio": None,
        "homepage_url": None,
        "avatar_url": None,
    }

    if user_root.is_dir():
        for category_dir, (category_name, primary_exts) in sorted(CATEGORY_MAP.items()):
            cat_path = user_root / category_dir
            if not cat_path.is_dir():
                continue

            for file_path in sorted(cat_path.rglob("*")):
                if not file_path.is_file() or file_path.is_symlink():
                    continue
                if any(part.startswith(".") for part in file_path.relative_to(user_root).parts):
                    continue

                ext = match_primary_extension(file_path.name, primary_exts)
                if ext is None:
                    continue

                stem = strip_extension(file_path.name, ext)
                rel_from_cat = file_path.relative_to(cat_path).as_posix()
                rel_slug = strip_extension(rel_from_cat, ext)
                rel_repo_path = posixpath.join("assets", username, category_dir, rel_from_cat)

                manifest = read_embedded_manifest(file_path, ext)
                meta = read_sidecar_meta(file_path, stem)

                def pick_str(key: str, default: str | None = None) -> str | None:
                    for src in (meta, manifest):
                        val = src.get(key)
                        if isinstance(val, str) and val.strip():
                            return val.strip()
                    return default

                name = pick_str("name", slug_to_title(stem)) or slug_to_title(stem)
                description = pick_str("description", "") or ""
                version = pick_str("version", "1.0.0") or "1.0.0"
                asset_license = pick_str("license")  # None when omitted (user decides license)
                min_app_version = pick_str("min_app_version")

                tags = collect_string_list(meta.get("tags")) or collect_string_list(manifest.get("tags"))
                if not tags and isinstance(manifest.get("animations"), list):
                    derived_tags: list[str] = []
                    for anim in manifest["animations"]:
                        if isinstance(anim, dict):
                            derived_tags.extend(collect_string_list(anim.get("tags")))
                    tags = collect_string_list(derived_tags)

                body_types = collect_string_list(meta.get("body_types"))
                if not body_types and isinstance(manifest.get("characters"), list):
                    derived_bt: list[str] = []
                    for ch in manifest["characters"]:
                        if isinstance(ch, dict):
                            derived_bt.extend(collect_string_list(ch.get("body_types")))
                    body_types = collect_string_list(derived_bt)

                thumb_path = find_thumbnail(file_path, stem, user_root, meta)
                thumb_url: str | None = None
                if thumb_path is not None:
                    thumb_rel = posixpath.join("assets", username, thumb_path.relative_to(user_root).as_posix())
                    thumb_url = build_raw_url(raw_base_url, branch, thumb_rel)

                subcategory = infer_subcategory(file_path, ext, category_name, meta)
                explicit_deps = collect_string_list(meta.get("dependencies")) or collect_string_list(manifest.get("dependencies"))
                inferred_packs = [] if explicit_deps else infer_referenced_pack_ids(file_path, ext)
                pack_id = manifest.get("pack_id").strip() if isinstance(manifest.get("pack_id"), str) and manifest["pack_id"].strip() else None
                content_warnings = collect_string_list(meta.get("content_warnings")) or collect_string_list(manifest.get("content_warnings"))
                is_nsfw = bool(meta.get("nsfw") is True or manifest.get("nsfw") is True)
                if not is_nsfw and any(t.lower() in NSFW_TRIGGER_TAGS for t in tags):
                    is_nsfw = True

                item_id = f"{username}/{category_dir}/{rel_slug}"
                digest = sha256_file(file_path)
                file_size = file_path.stat().st_size

                # Preserve previous updated_utc when content & metadata are unchanged.
                item_updated_utc = now
                prev = prev_by_id.get(item_id)
                if (
                    prev is not None
                    and prev.get("sha256") == digest
                    and prev.get("version") == version
                    and prev.get("name") == name
                    and prev.get("description") == description
                    and prev.get("license") == asset_license
                    and bool(prev.get("nsfw", False)) == is_nsfw
                    and (prev.get("tags") or []) == tags
                    and isinstance(prev.get("updated_utc"), str)
                    and prev["updated_utc"].strip()
                ):
                    item_updated_utc = prev["updated_utc"]

                item: dict[str, Any] = {
                    "id": item_id,
                    "author": username,
                    "category": category_name,
                    "subcategory": subcategory,
                    "name": name,
                    "description": description,
                    "version": version,
                    "license": asset_license,
                    "format": ext.lstrip("."),
                    "tags": tags,
                    "body_types": body_types,
                    "nsfw": is_nsfw,
                    "content_warnings": content_warnings,
                    "dependencies": explicit_deps,
                    "download_url": build_raw_url(raw_base_url, branch, rel_repo_path),
                    "sha256": digest,
                    "size_bytes": file_size,
                    "thumbnail_url": thumb_url,
                    "updated_utc": item_updated_utc,
                    "min_app_version": min_app_version,
                }
                if pack_id:
                    item["pack_id"] = pack_id
                if inferred_packs:
                    item["_inferred_pack_ids"] = inferred_packs
                items.append(item)

    items.sort(key=lambda x: x["id"].lower())

    category_counts: dict[str, int] = {}
    total_size = 0
    nsfw_count = 0
    for it in items:
        cat = str(it.get("category", ""))
        category_counts[cat] = category_counts.get(cat, 0) + 1
        total_size += int(it.get("size_bytes", 0))
        if it.get("nsfw") is True:
            nsfw_count += 1

    return {
        "schema_version": SCHEMA_VERSION,
        "author": username,
        "display_name": profile["display_name"],
        "bio": profile["bio"],
        "homepage_url": profile["homepage_url"],
        "avatar_url": profile["avatar_url"],
        "branch": branch,
        "item_count": len(items),
        "nsfw_count": nsfw_count,
        "total_size_bytes": total_size,
        "categories": dict(sorted(category_counts.items())),
        "updated_utc": now,
        "items": items,
    }


def merge_shards(
    indexes_dir: Path,
    output_path: Path,
    feed_id: str = DEFAULT_FEED_ID,
    name: str = DEFAULT_FEED_NAME,
    description: str = DEFAULT_FEED_DESCRIPTION,
    homepage_url: str = DEFAULT_HOMEPAGE_URL,
    raw_base_url: str = DEFAULT_RAW_BASE_URL,
    timestamp: str | None = None,
) -> dict[str, Any]:
    now = timestamp or utc_now_iso()
    merged_items: list[dict[str, Any]] = []
    authors: list[dict[str, Any]] = []
    global_categories: dict[str, int] = {}

    if indexes_dir.is_dir():
        for shard_file in sorted(indexes_dir.glob("*.json")):
            if not shard_file.is_file():
                continue
            data = json.loads(shard_file.read_text(encoding="utf-8"))
            shard_items = data.get("items", [])
            if not isinstance(shard_items, list) or not shard_items:
                continue

            merged_items.extend(shard_items)

            author_cats: dict[str, int] = {}
            author_bytes = 0
            author_nsfw = 0
            for it in shard_items:
                cat = str(it.get("category", ""))
                author_cats[cat] = author_cats.get(cat, 0) + 1
                global_categories[cat] = global_categories.get(cat, 0) + 1
                author_bytes += int(it.get("size_bytes", 0))
                if it.get("nsfw") is True:
                    author_nsfw += 1

            author_login = str(data.get("author") or shard_file.stem)
            authors.append({
                "author": author_login,
                "display_name": str(data.get("display_name") or author_login),
                "bio": data.get("bio"),
                "homepage_url": data.get("homepage_url"),
                "avatar_url": data.get("avatar_url"),
                "item_count": len(shard_items),
                "nsfw_count": author_nsfw,
                "categories": dict(sorted(author_cats.items())),
                "total_size_bytes": author_bytes,
                "updated_utc": data.get("updated_utc") or now,
                "shard_url": build_raw_url(raw_base_url, "master", f"indexes/{shard_file.name}"),
            })

    merged_items.sort(key=lambda x: str(x.get("id", "")).lower())
    authors.sort(key=lambda a: a["author"].lower())

    # Resolve inferred pack_ids to canonical catalog item IDs across all shards.
    pack_id_to_item_id: dict[str, str] = {}
    for it in merged_items:
        pid = it.get("pack_id")
        if isinstance(pid, str) and pid.strip():
            pack_id_to_item_id.setdefault(pid.strip(), str(it["id"]))

    cleaned_items: list[dict[str, Any]] = []
    for it in merged_items:
        item_copy = dict(it)
        inferred = item_copy.pop("_inferred_pack_ids", None)
        deps = list(item_copy.get("dependencies") or [])
        if isinstance(inferred, list):
            for pid in inferred:
                resolved = pack_id_to_item_id.get(str(pid))
                if resolved and resolved != item_copy["id"] and resolved not in deps:
                    deps.append(resolved)
        item_copy["dependencies"] = sorted(set(deps))
        cleaned_items.append(item_copy)

    total_size_bytes = sum(int(it.get("size_bytes", 0)) for it in cleaned_items)
    total_nsfw_items = sum(1 for it in cleaned_items if it.get("nsfw") is True)

    catalog = {
        "schema_version": SCHEMA_VERSION,
        "feed_id": feed_id,
        "name": name,
        "description": description,
        "homepage_url": homepage_url,
        "guidelines_url": DEFAULT_GUIDELINES_URL,
        "updated_utc": now,
        "stats": {
            "total_items": len(cleaned_items),
            "total_authors": len(authors),
            "nsfw_items": total_nsfw_items,
            "total_size_bytes": total_size_bytes,
        },
        "categories": dict(sorted(global_categories.items())),
        "authors": authors,
        "items": cleaned_items,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return catalog


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build modular-render-community index shards and merged index.json.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_user = sub.add_parser("update-user", help="Scan assets/<username>/ and write indexes/<username>.json.")
    p_user.add_argument("--assets-root", type=Path, required=True, help="Path to assets/ directory on user branch.")
    p_user.add_argument("--username", required=True, help="GitHub username.")
    p_user.add_argument("--branch", help="Branch name (defaults to user/<username>).")
    p_user.add_argument("--indexes-dir", type=Path, required=True, help="Path to indexes/ directory on master.")
    p_user.add_argument("--raw-base-url", default=DEFAULT_RAW_BASE_URL)
    p_user.add_argument("--timestamp", help="Optional fixed UTC ISO-8601 timestamp.")

    p_merge = sub.add_parser("merge", help="Merge indexes/*.json into root index.json.")
    p_merge.add_argument("--indexes-dir", type=Path, required=True)
    p_merge.add_argument("--output", type=Path, required=True)
    p_merge.add_argument("--feed-id", default=DEFAULT_FEED_ID)
    p_merge.add_argument("--name", default=DEFAULT_FEED_NAME)
    p_merge.add_argument("--description", default=DEFAULT_FEED_DESCRIPTION)
    p_merge.add_argument("--homepage-url", default=DEFAULT_HOMEPAGE_URL)
    p_merge.add_argument("--timestamp", help="Optional fixed UTC ISO-8601 timestamp.")

    args = parser.parse_args(argv)

    if args.command == "update-user":
        branch = args.branch or f"user/{args.username}"
        args.indexes_dir.mkdir(parents=True, exist_ok=True)
        shard_path = args.indexes_dir / f"{args.username}.json"
        previous_shard: dict[str, Any] | None = None
        if shard_path.is_file():
            try:
                previous_shard = json.loads(shard_path.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                previous_shard = None

        shard = build_user_shard(
            assets_root=args.assets_root.resolve(),
            username=args.username,
            branch=branch,
            raw_base_url=args.raw_base_url,
            timestamp=args.timestamp,
            previous_shard=previous_shard,
        )
        if shard["items"]:
            shard_path.write_text(json.dumps(shard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"Wrote {len(shard['items'])} item(s) to {shard_path}")
        else:
            if shard_path.exists():
                shard_path.unlink()
                print(f"Removed empty shard {shard_path}")
            else:
                print(f"No items found for {args.username}; no shard created.")
        return 0

    if args.command == "merge":
        catalog = merge_shards(
            indexes_dir=args.indexes_dir.resolve(),
            output_path=args.output.resolve(),
            feed_id=args.feed_id,
            name=args.name,
            description=args.description,
            homepage_url=args.homepage_url,
            timestamp=args.timestamp,
        )
        print(f"Merged {len(catalog['items'])} total item(s) into {args.output}")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
