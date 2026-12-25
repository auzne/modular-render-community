#!/usr/bin/env python3
"""Validate community asset contributions and index PRs for modular-render-community.

Pure Python standard library implementation designed to run safely on untrusted
PR payloads without executing, importing, or building any file from the PR.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import stat
import subprocess
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

MAX_SINGLE_FILE_BYTES = 25 * 1024 * 1024        # 25 MB
MAX_TOTAL_PR_BYTES = 50 * 1024 * 1024           # 50 MB
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
MAX_ZIP_COMPRESSION_RATIO = 20.0
MIN_RATIO_CHECK_COMPRESSED_BYTES = 1024

ALLOWED_CATEGORY_DIRS = frozenset({
    "packs", "models", "props", "animations", "scenes", "prefabs",
    "shaders", "luts", "themes", "skyboxes", "audio",
})

VALID_INDEX_CATEGORIES = frozenset({
    "pack", "model", "prop", "animation", "scene", "prefab",
    "shader", "lut", "theme", "skybox", "audio",
})

# Compound extensions checked before single suffixes.
COMPOUND_EXTENSIONS = (".mrprefab.json", ".mrpose.json", ".mrtheme.json", ".rhubarb.json", ".meta.json")

ALLOWED_PROFILE_ROOT_FILES = frozenset({
    "profile.json", "avatar.png", "avatar.jpg", "avatar.jpeg", "avatar.webp",
})

ALLOWED_EXTENSIONS_BY_CATEGORY: dict[str, frozenset[str]] = {
    "packs": frozenset({
        ".mrpack", ".mranim", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "models": frozenset({
        ".glb", ".gltf", ".vrm", ".fbx", ".pmx", ".pmd", ".dae",
        ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "props": frozenset({
        ".glb", ".gltf", ".fbx", ".pmx", ".pmd", ".dae", ".mrprefab.json",
        ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "animations": frozenset({
        ".bvh", ".vmd", ".vpd", ".mrpose.json", ".mranim",
        ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "scenes": frozenset({
        ".mrender", ".mrprefab.json", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "prefabs": frozenset({
        ".mrprefab.json", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "shaders": frozenset({
        ".gdshader", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "luts": frozenset({
        ".cube", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "themes": frozenset({
        ".mrtheme.json", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "skyboxes": frozenset({
        ".hdr", ".exr", ".meta.json", ".json", ".png", ".jpg", ".jpeg", ".webp", ".md",
    }),
    "audio": frozenset({
        ".wav", ".ogg", ".mp3", ".flac", ".rhubarb.json", ".meta.json", ".json", ".md",
    }),
}

ALLOWED_INNER_ZIP_EXTENSIONS = frozenset({
    ".json", ".glb", ".gltf", ".bin", ".vrm", ".fbx", ".pmx", ".pmd", ".dae",
    ".bvh", ".vmd", ".vpd", ".wav", ".ogg", ".mp3", ".flac",
    ".png", ".jpg", ".jpeg", ".webp", ".hdr", ".exr", ".cube", ".gdshader", ".abc",
    ".txt", ".md",
})

BLOCKED_EXECUTABLE_EXTENSIONS = frozenset({
    ".exe", ".dll", ".so", ".dylib", ".sh", ".bash", ".zsh", ".fish",
    ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".py", ".pyc", ".pyo", ".pyw",
    ".js", ".mjs", ".cjs", ".ts", ".cs", ".gd", ".gdextension", ".wasm",
    ".apk", ".app", ".msi", ".dmg", ".deb", ".rpm", ".jar", ".class",
    ".mrplugin", ".com", ".scr", ".vbs", ".vbe", ".hta", ".elf", ".run",
    ".appimage", ".php", ".rb", ".pl", ".lua", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
})

EXECUTABLE_MAGIC_PREFIXES: tuple[tuple[bytes, str], ...] = (
    (b"\x7fELF", "ELF executable"),
    (b"MZ", "Windows PE/DOS executable"),
    (b"\xfe\xed\xfa\xce", "Mach-O 32-bit executable"),
    (b"\xce\xfa\xed\xfe", "Mach-O 32-bit LE executable"),
    (b"\xfe\xed\xfa\xcf", "Mach-O 64-bit executable"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 64-bit LE executable"),
    (b"\xca\xfe\xba\xbe", "Mach-O universal / Java class binary"),
    (b"#!", "Script shebang"),
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_files: list[str] = field(default_factory=list)
    total_bytes: int = 0

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def get_effective_extension(filename: str) -> str:
    lower = filename.lower()
    for compound in COMPOUND_EXTENSIONS:
        if lower.endswith(compound):
            return compound
    _, ext = posixpath.splitext(lower)
    return ext


def check_executable_magic(header: bytes) -> str | None:
    for magic, label in EXECUTABLE_MAGIC_PREFIXES:
        if header.startswith(magic):
            return label
    return None


def normalize_rel_path(raw_path: str) -> str:
    p = raw_path.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def has_unsafe_path_segment(rel_path: str) -> str | None:
    if not rel_path or rel_path.startswith("/") or ":" in rel_path.split("/")[0]:
        return "Absolute or drive-qualified path is not allowed."
    parts = rel_path.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return f"Invalid path segment '{part}'."
        if part.startswith("."):
            return f"Hidden file or directory '{part}' is not allowed."
    return None


def validate_magic_bytes(ext: str, data: bytes, label: str, errors: list[str]) -> None:
    header = data[:64]
    exec_hit = check_executable_magic(header)
    if exec_hit is not None:
        errors.append(f"{label}: blocked binary/script header detected ({exec_hit}).")
        return

    if ext in (".mrpack", ".mranim", ".mrender"):
        if not header.startswith(b"PK\x03\x04"):
            errors.append(f"{label}: expected ZIP archive header (PK\\x03\\x04) for '{ext}'.")
    elif ext in (".glb", ".vrm"):
        if not header.startswith(b"glTF"):
            errors.append(f"{label}: expected glTF binary header ('glTF') for '{ext}'.")
    elif ext == ".pmx":
        if not header.startswith(b"PMX "):
            errors.append(f"{label}: expected MMD PMX header ('PMX ').")
    elif ext == ".pmd":
        if not header.startswith(b"Pmd"):
            errors.append(f"{label}: expected MMD PMD header ('Pmd').")
    elif ext == ".vmd":
        if not header.startswith(b"Vocaloid Motion Data"):
            errors.append(f"{label}: expected MMD VMD header ('Vocaloid Motion Data').")
    elif ext == ".png":
        if not header.startswith(b"\x89PNG\r\n\x1a\n"):
            errors.append(f"{label}: invalid PNG signature.")
    elif ext in (".jpg", ".jpeg"):
        if not header.startswith(b"\xff\xd8\xff"):
            errors.append(f"{label}: invalid JPEG signature.")
    elif ext == ".webp":
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            errors.append(f"{label}: invalid WebP signature.")
    elif ext == ".wav":
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            errors.append(f"{label}: invalid WAV signature.")
    elif ext == ".ogg":
        if not header.startswith(b"OggS"):
            errors.append(f"{label}: invalid OGG signature.")
    elif ext == ".flac":
        if not header.startswith(b"fLaC"):
            errors.append(f"{label}: invalid FLAC signature.")
    elif ext == ".exr":
        if not header.startswith(b"\x76\x2f\x31\x01"):
            errors.append(f"{label}: invalid OpenEXR signature.")
    elif ext == ".hdr":
        if not (header.startswith(b"#?RADIANCE") or header.startswith(b"#?RGBE")):
            errors.append(f"{label}: invalid Radiance HDR header.")
    elif ext in (".json", ".meta.json", ".mrprefab.json", ".mrpose.json", ".mrtheme.json", ".rhubarb.json", ".gltf"):
        if b"\x00" in data:
            errors.append(f"{label}: JSON file contains NUL bytes.")
            return
        try:
            text = data.decode("utf-8-sig")
            parsed = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"{label}: invalid UTF-8 JSON ({exc}).")
            return
        if ext == ".meta.json":
            validate_meta_json(parsed, label, errors)
    elif ext in (".dae", ".bvh", ".md", ".gdshader", ".cube"):
        if b"\x00" in data:
            errors.append(f"{label}: text asset contains NUL bytes.")
            return
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            errors.append(f"{label}: invalid UTF-8 text ({exc}).")
    elif ext == ".vpd":
        if b"\x00" in data:
            errors.append(f"{label}: VPD pose file contains NUL bytes.")


def validate_meta_json(parsed: object, label: str, errors: list[str]) -> None:
    if not isinstance(parsed, dict):
        errors.append(f"{label}: metadata JSON must be an object.")
        return

    for str_field in ("name", "description", "version", "license", "thumbnail", "min_app_version"):
        if str_field in parsed and parsed[str_field] is not None and not isinstance(parsed[str_field], str):
            errors.append(f"{label}: field '{str_field}' must be a string.")

    for list_field in ("tags", "body_types", "dependencies", "content_warnings"):
        if list_field in parsed and parsed[list_field] is not None:
            val = parsed[list_field]
            if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                errors.append(f"{label}: field '{list_field}' must be an array of strings.")

    if "nsfw" in parsed and parsed["nsfw"] is not None and not isinstance(parsed["nsfw"], bool):
        errors.append(f"{label}: field 'nsfw' must be a boolean (true or false).")


def validate_zip_archive(file_path: Path, ext: str, label: str, errors: list[str]) -> None:
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if not infos:
                errors.append(f"{label}: ZIP archive is empty.")
                return

            total_uncompressed = 0
            entry_names: set[str] = set()

            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.endswith("/"):
                    continue

                if info.flag_bits & 0x1:
                    errors.append(f"{label}: encrypted ZIP entry '{name}' is not allowed.")
                    continue

                # Check Unix symlink mode bits stored in external_attr.
                unix_mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(unix_mode):
                    errors.append(f"{label}: symlink ZIP entry '{name}' is not allowed.")
                    continue

                if name.startswith("/") or ":" in name.split("/")[0]:
                    errors.append(f"{label}: absolute ZIP entry path '{name}' is not allowed.")
                    continue

                segments = name.split("/")
                if any(seg in ("", ".", "..") for seg in segments):
                    errors.append(f"{label}: unsafe ZIP entry path '{name}' (traversal/empty segment).")
                    continue

                total_uncompressed += info.file_size
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    errors.append(
                        f"{label}: uncompressed archive size exceeds "
                        f"{MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit."
                    )
                    return

                if info.compress_size >= MIN_RATIO_CHECK_COMPRESSED_BYTES:
                    ratio = info.file_size / max(1, info.compress_size)
                    if ratio > MAX_ZIP_COMPRESSION_RATIO:
                        errors.append(
                            f"{label}: entry '{name}' exceeds max compression ratio "
                            f"({ratio:.1f}:1 > {MAX_ZIP_COMPRESSION_RATIO:.0f}:1)."
                        )
                        continue
                elif info.file_size > MAX_SINGLE_FILE_BYTES:
                    errors.append(f"{label}: entry '{name}' uncompressed size exceeds single-file cap.")
                    continue

                inner_ext = get_effective_extension(segments[-1])
                base_ext = posixpath.splitext(segments[-1].lower())[1]
                if inner_ext in BLOCKED_EXECUTABLE_EXTENSIONS or base_ext in BLOCKED_EXECUTABLE_EXTENSIONS:
                    errors.append(f"{label}: blocked executable file inside archive: '{name}'.")
                    continue

                if base_ext not in ALLOWED_INNER_ZIP_EXTENSIONS:
                    errors.append(f"{label}: disallowed file extension '{base_ext}' inside archive: '{name}'.")
                    continue

                # Inspect header of inner entry for disguised executables.
                with zf.open(info, "r") as ef:
                    head = ef.read(64)
                exec_hit = check_executable_magic(head)
                if exec_hit is not None:
                    errors.append(f"{label}: inner entry '{name}' has blocked binary header ({exec_hit}).")
                    continue

                entry_names.add(name)

            if ext in (".mrpack", ".mranim"):
                if "manifest.json" not in entry_names:
                    errors.append(f"{label}: '{ext}' archive must contain 'manifest.json' at root.")
                else:
                    try:
                        manifest = json.loads(zf.read("manifest.json").decode("utf-8-sig"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        errors.append(f"{label}: invalid 'manifest.json' ({exc}).")
                    else:
                        if not isinstance(manifest, dict):
                            errors.append(f"{label}: 'manifest.json' must be a JSON object.")
                        else:
                            if not isinstance(manifest.get("pack_id"), str) or not manifest["pack_id"].strip():
                                errors.append(f"{label}: 'manifest.json' missing non-empty 'pack_id'.")
                            if not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
                                errors.append(f"{label}: 'manifest.json' missing non-empty 'name'.")
                            anims = manifest.get("animations")
                            chars = manifest.get("characters")
                            has_anims = isinstance(anims, list) and len(anims) > 0
                            has_chars = isinstance(chars, list) and len(chars) > 0
                            if not has_anims and not has_chars:
                                errors.append(
                                    f"{label}: 'manifest.json' must contain at least one animation or character."
                                )
            elif ext == ".mrender":
                json_candidates = [n for n in ("project.json", "scene.json", "manifest.json") if n in entry_names]
                if not json_candidates:
                    errors.append(
                        f"{label}: '.mrender' archive must contain 'project.json', 'scene.json', or 'manifest.json'."
                    )
                else:
                    for cand in json_candidates:
                        try:
                            json.loads(zf.read(cand).decode("utf-8-sig"))
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            errors.append(f"{label}: invalid '{cand}' ({exc}).")
    except zipfile.BadZipFile as exc:
        errors.append(f"{label}: corrupt ZIP archive ({exc}).")


def validate_contribution(
    repo_root: Path,
    pr_author: str,
    changed_entries: Iterable[tuple[str, str]],
) -> ValidationResult:
    """Validate a PR's changed files.

    changed_entries yields (status, rel_path) where status is 'A', 'M', 'D', etc.
    """
    result = ValidationResult()

    if not pr_author or not USERNAME_RE.match(pr_author):
        result.errors.append(f"Invalid GitHub PR author username '{pr_author}'.")
        return result

    expected_prefix = f"assets/{pr_author}/"
    entries = [(status.upper(), normalize_rel_path(path)) for status, path in changed_entries if path.strip()]

    if not entries:
        result.errors.append("PR contains no changed files.")
        return result

    for status, rel_path in entries:
        unsafe = has_unsafe_path_segment(rel_path)
        if unsafe:
            result.errors.append(f"{rel_path}: {unsafe}")
            continue

        if not rel_path.startswith(expected_prefix):
            result.errors.append(
                f"{rel_path}: PR author '{pr_author}' may only modify files under '{expected_prefix}'."
            )
            continue

        sub_path = rel_path[len(expected_prefix):]
        parts = sub_path.split("/")
        is_profile_root_file = len(parts) == 1 and parts[0].lower() in ALLOWED_PROFILE_ROOT_FILES

        if not is_profile_root_file:
            if len(parts) < 2:
                result.errors.append(
                    f"{rel_path}: files must be placed inside one of {sorted(ALLOWED_CATEGORY_DIRS)} "
                    f"under '{expected_prefix}' (or be an optional profile.json / avatar image)."
                )
                continue

            category_dir = parts[0]
            if category_dir not in ALLOWED_CATEGORY_DIRS:
                result.errors.append(
                    f"{rel_path}: directory '{category_dir}' is not allowed. "
                    f"Use one of: {', '.join(sorted(ALLOWED_CATEGORY_DIRS))}."
                )
                continue
        else:
            category_dir = "__profile__"

        result.checked_files.append(rel_path)

        # Deletions are allowed within the author's own namespace.
        if status.startswith("D"):
            continue

        filename = parts[-1]
        ext = get_effective_extension(filename)
        single_ext = posixpath.splitext(filename.lower())[1]

        if ext in BLOCKED_EXECUTABLE_EXTENSIONS or single_ext in BLOCKED_EXECUTABLE_EXTENSIONS:
            result.errors.append(f"{rel_path}: blocked executable/script extension '{single_ext or ext}'.")
            continue

        if not is_profile_root_file:
            allowed_exts = ALLOWED_EXTENSIONS_BY_CATEGORY[category_dir]
            if ext not in allowed_exts:
                result.errors.append(
                    f"{rel_path}: extension '{ext or '(none)'}' is not allowed in '{category_dir}/'. "
                    f"Allowed: {', '.join(sorted(allowed_exts))}."
                )
                continue

        abs_path = repo_root / rel_path
        if abs_path.is_symlink():
            result.errors.append(f"{rel_path}: symbolic links are not allowed.")
            continue

        if not abs_path.is_file():
            result.errors.append(f"{rel_path}: file does not exist on disk.")
            continue

        size = abs_path.stat().st_size
        if size == 0:
            result.errors.append(f"{rel_path}: empty file (0 bytes) is not allowed.")
            continue

        if size > MAX_SINGLE_FILE_BYTES:
            result.errors.append(
                f"{rel_path}: file size {size / (1024 * 1024):.2f} MB exceeds "
                f"{MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB single-file limit."
            )
            continue

        result.total_bytes += size

        # Read file bytes for header/text validation (read full only for text/small files).
        if ext in (".json", ".meta.json", ".mrprefab.json", ".mrpose.json", ".mrtheme.json", ".rhubarb.json", ".gltf", ".dae", ".bvh", ".vpd", ".md", ".gdshader", ".cube"):
            data = abs_path.read_bytes()
        else:
            with abs_path.open("rb") as fh:
                data = fh.read(64)

        validate_magic_bytes(ext, data, rel_path, result.errors)

        if ext in (".mrpack", ".mranim", ".mrender"):
            validate_zip_archive(abs_path, ext, rel_path, result.errors)

    if result.total_bytes > MAX_TOTAL_PR_BYTES:
        result.errors.append(
            f"Total added/modified PR size {result.total_bytes / (1024 * 1024):.2f} MB exceeds "
            f"{MAX_TOTAL_PR_BYTES // (1024 * 1024)} MB limit."
        )

    return result


def validate_index_pr(repo_root: Path, changed_entries: Iterable[tuple[str, str]]) -> ValidationResult:
    """Validate that a bot PR to master modifies only index.json / indexes/*.json cleanly."""
    result = ValidationResult()
    entries = [(status.upper(), normalize_rel_path(path)) for status, path in changed_entries if path.strip()]

    if not entries:
        result.errors.append("Index PR contains no changed files.")
        return result

    for status, rel_path in entries:
        is_root_index = rel_path == "index.json"
        is_shard = (
            rel_path.startswith("indexes/")
            and rel_path.endswith(".json")
            and "/" not in rel_path[len("indexes/"):]
        )
        if not is_root_index and not is_shard:
            result.errors.append(
                f"{rel_path}: index PRs may only modify 'index.json' and 'indexes/<username>.json'."
            )
            continue

        result.checked_files.append(rel_path)
        if status.startswith("D"):
            continue

        abs_path = repo_root / rel_path
        if abs_path.is_symlink() or not abs_path.is_file():
            result.errors.append(f"{rel_path}: missing or symlinked index file.")
            continue

        try:
            doc = json.loads(abs_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            result.errors.append(f"{rel_path}: invalid JSON ({exc}).")
            continue

        if not isinstance(doc, dict):
            result.errors.append(f"{rel_path}: root must be a JSON object.")
            continue

        if doc.get("schema_version") not in (1, 2):
            result.errors.append(f"{rel_path}: schema_version must be 1 or 2.")

        items = doc.get("items")
        if not isinstance(items, list):
            result.errors.append(f"{rel_path}: 'items' must be a JSON array.")
            continue

        seen_ids: set[str] = set()
        for i, item in enumerate(items):
            prefix = f"{rel_path}: items[{i}]"
            if not isinstance(item, dict):
                result.errors.append(f"{prefix} must be an object.")
                continue
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id.strip():
                result.errors.append(f"{prefix} missing 'id'.")
            elif item_id in seen_ids:
                result.errors.append(f"{prefix} duplicate id '{item_id}'.")
            else:
                seen_ids.add(item_id)

            sha = item.get("sha256")
            if not isinstance(sha, str) or not SHA256_RE.match(sha):
                result.errors.append(f"{prefix} invalid 'sha256'.")

            dl = item.get("download_url")
            if not isinstance(dl, str) or not dl.startswith("https://"):
                result.errors.append(f"{prefix} 'download_url' must be an https:// URL.")

            if item.get("category") not in VALID_INDEX_CATEGORIES:
                result.errors.append(f"{prefix} invalid category '{item.get('category')}'.")

            deps = item.get("dependencies")
            if deps is not None and (not isinstance(deps, list) or not all(isinstance(d, str) for d in deps)):
                result.errors.append(f"{prefix} 'dependencies' must be an array of strings when present.")

            nsfw = item.get("nsfw")
            if nsfw is not None and not isinstance(nsfw, bool):
                result.errors.append(f"{prefix} 'nsfw' must be a boolean when present.")

            warnings = item.get("content_warnings")
            if warnings is not None and (not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings)):
                result.errors.append(f"{prefix} 'content_warnings' must be an array of strings when present.")

        if is_root_index:
            authors = doc.get("authors")
            if authors is not None and not isinstance(authors, list):
                result.errors.append(f"{rel_path}: 'authors' must be a JSON array when present.")
            categories = doc.get("categories")
            if categories is not None and not isinstance(categories, dict):
                result.errors.append(f"{rel_path}: 'categories' must be a JSON object when present.")
            stats = doc.get("stats")
            if stats is not None and not isinstance(stats, dict):
                result.errors.append(f"{rel_path}: 'stats' must be a JSON object when present.")

    return result


def collect_git_changed_entries(repo_root: Path, base_ref: str, head_ref: str) -> list[tuple[str, str]]:
    cmd = ["git", "-C", str(repo_root), "diff", "--name-status", "--no-renames", f"{base_ref}...{head_ref}"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    entries: list[tuple[str, str]] = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        if len(parts) == 2:
            entries.append((parts[0].strip(), parts[1].strip()))
    return entries


def read_changed_files_list(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        if "\t" in line:
            status, rel = line.split("\t", 1)
            entries.append((status.strip(), rel.strip()))
        else:
            entries.append(("A", line))
    return entries


def format_summary(result: ValidationResult, mode: str) -> str:
    lines = [
        f"## Modular Render Community Validation ({mode})",
        "",
        f"- **Status:** {'PASSED' if result.ok else 'FAILED'}",
        f"- **Files checked:** {len(result.checked_files)}",
    ]
    if mode == "contribution":
        lines.append(f"- **Total added/modified size:** {result.total_bytes / (1024 * 1024):.2f} MB")
    if result.errors:
        lines.append("")
        lines.append("### Errors")
        for err in result.errors:
            lines.append(f"- {err}")
    if result.warnings:
        lines.append("")
        lines.append("### Warnings")
        for warn in result.warnings:
            lines.append(f"- {warn}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate modular-render-community PRs.")
    parser.add_argument("--repo-root", type=Path, default=Path("."), help="Repository root path.")
    parser.add_argument("--pr-author", help="GitHub username of the PR author.")
    parser.add_argument("--validate-index-pr", action="store_true", help="Validate index-only PR to master.")
    parser.add_argument("--base-ref", help="Git base ref for diffing changed files.")
    parser.add_argument("--head-ref", default="HEAD", help="Git head ref for diffing changed files.")
    parser.add_argument("--changed-files-file", type=Path, help="File listing changed paths (optional STATUS\\tPATH).")
    parser.add_argument("--files", nargs="*", help="Explicit list of relative file paths to validate.")
    parser.add_argument("--summary-file", type=Path, help="Write Markdown summary (e.g. $GITHUB_STEP_SUMMARY).")

    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()

    if args.changed_files_file:
        entries = read_changed_files_list(args.changed_files_file)
    elif args.base_ref:
        entries = collect_git_changed_entries(repo_root, args.base_ref, args.head_ref)
    elif args.files:
        entries = [("A", f) for f in args.files]
    else:
        parser.error("Provide one of --changed-files-file, --base-ref, or --files.")
        return 2

    if args.validate_index_pr:
        mode = "index"
        result = validate_index_pr(repo_root, entries)
    else:
        if not args.pr_author:
            parser.error("--pr-author is required unless --validate-index-pr is set.")
            return 2
        mode = "contribution"
        result = validate_contribution(repo_root, args.pr_author, entries)

    summary = format_summary(result, mode)
    print(summary)
    if args.summary_file:
        with args.summary_file.open("a", encoding="utf-8") as fh:
            fh.write(summary)

    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
