#!/usr/bin/env python3
"""Unit tests for modular-render-community validation and index generation tools."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS_DIR))

import generate_index  # noqa: E402
import validate_contribution as vc  # noqa: E402


def make_valid_glb(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Minimal 12-byte glTF 2.0 binary header
    path.write_bytes(b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00")


def make_valid_png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)


def make_valid_mrpack(path: Path, pack_id: str = "demo_pack", version: str = "1.2.0") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "pack_id": pack_id,
        "name": "Demo Pack",
        "version": version,
        "license": "CC-BY-4.0",
        "description": "A demo community pack.",
        "animations": [
            {
                "group_id": "idle",
                "animation_id": "stand",
                "display_name": "Stand",
                "tags": ["idle", "casual"],
            }
        ],
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("clips/stand.glb", b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00")


def make_valid_mrender(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.json", json.dumps({"schema_version": 1, "name": "Demo Scene"}))


class CommunityValidatorTests(unittest.TestCase):
    def test_valid_assets_pass_all_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_valid_mrpack(root / "assets/alice/packs/cool.mrpack")
            make_valid_png(root / "assets/alice/packs/cool.png")
            make_valid_glb(root / "assets/alice/models/hero.glb")
            make_valid_mrender(root / "assets/alice/scenes/stage.mrender")
            bvh = root / "assets/alice/animations/walk.bvh"
            bvh.parent.mkdir(parents=True, exist_ok=True)
            bvh.write_text("HIERARCHY\nROOT Hips\n{\n}\n", encoding="utf-8")

            entries = [
                ("A", "assets/alice/packs/cool.mrpack"),
                ("A", "assets/alice/packs/cool.png"),
                ("A", "assets/alice/models/hero.glb"),
                ("A", "assets/alice/scenes/stage.mrender"),
                ("A", "assets/alice/animations/walk.bvh"),
            ]
            res = vc.validate_contribution(root, "alice", entries)
            self.assertTrue(res.ok, f"Unexpected errors: {res.errors}")
            self.assertEqual(len(res.checked_files), 5)

    def test_rejects_wrong_username_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_valid_glb(root / "assets/bob/models/hero.glb")
            res = vc.validate_contribution(root, "alice", [("A", "assets/bob/models/hero.glb")])
            self.assertFalse(res.ok)
            self.assertTrue(any("may only modify files under 'assets/alice/'" in e for e in res.errors))

    def test_rejects_modifying_workflows_or_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.json").write_text("{}", encoding="utf-8")
            res = vc.validate_contribution(root, "alice", [("M", "index.json")])
            self.assertFalse(res.ok)

    def test_rejects_executables_and_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for bad in ("run.exe", "script.sh", "tool.py", "mod.mrplugin"):
                p = root / "assets/alice/packs" / bad
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"hello")
                res = vc.validate_contribution(root, "alice", [("A", f"assets/alice/packs/{bad}")])
                self.assertFalse(res.ok, f"Expected {bad} to be rejected")

    def test_rejects_disguised_elf_or_pe_magic_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_glb = root / "assets/alice/models/evil.glb"
            fake_glb.parent.mkdir(parents=True, exist_ok=True)
            fake_glb.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 16)
            res = vc.validate_contribution(root, "alice", [("A", "assets/alice/models/evil.glb")])
            self.assertFalse(res.ok)
            self.assertTrue(any("ELF" in e for e in res.errors))

            fake_pe = root / "assets/alice/models/pe.fbx"
            fake_pe.write_bytes(b"MZ\x90\x00" + b"\x00" * 16)
            res2 = vc.validate_contribution(root, "alice", [("A", "assets/alice/models/pe.fbx")])
            self.assertFalse(res2.ok)
            self.assertTrue(any("PE/DOS" in e for e in res2.errors))

    def test_rejects_zip_path_traversal_and_nested_exe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_zip = root / "assets/alice/packs/traversal.mrpack"
            bad_zip.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"pack_id": "x", "name": "X", "animations": [{}]}))
                zf.writestr("../escape.glb", b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00")
            res = vc.validate_contribution(root, "alice", [("A", "assets/alice/packs/traversal.mrpack")])
            self.assertFalse(res.ok)
            self.assertTrue(any("traversal" in e for e in res.errors))

            exe_zip = root / "assets/alice/packs/nested_exe.mrpack"
            with zipfile.ZipFile(exe_zip, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"pack_id": "x", "name": "X", "animations": [{}]}))
                zf.writestr("clips/payload.dll", b"MZ\x90\x00")
            res2 = vc.validate_contribution(root, "alice", [("A", "assets/alice/packs/nested_exe.mrpack")])
            self.assertFalse(res2.ok)
            self.assertTrue(any("blocked executable" in e for e in res2.errors))

    def test_rejects_mrpack_without_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "assets/alice/packs/no_manifest.mrpack"
            p.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("clips/a.glb", b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00")
            res = vc.validate_contribution(root, "alice", [("A", "assets/alice/packs/no_manifest.mrpack")])
            self.assertFalse(res.ok)
            self.assertTrue(any("manifest.json" in e for e in res.errors))

    def test_allows_deletion_in_own_namespace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res = vc.validate_contribution(root, "alice", [("D", "assets/alice/models/old.glb")])
            self.assertTrue(res.ok, f"Unexpected errors: {res.errors}")

    def test_rejects_symlinks_and_hidden_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "assets/alice/models/real.glb"
            make_valid_glb(target)
            link = root / "assets/alice/models/link.glb"
            os.symlink(target, link)
            res = vc.validate_contribution(root, "alice", [("A", "assets/alice/models/link.glb")])
            self.assertFalse(res.ok)
            self.assertTrue(any("symbolic links" in e for e in res.errors))

            hidden = root / "assets/alice/models/.DS_Store"
            hidden.write_bytes(b"junk")
            res2 = vc.validate_contribution(root, "alice", [("A", "assets/alice/models/.DS_Store")])
            self.assertFalse(res2.ok)


class CommunityIndexGeneratorTests(unittest.TestCase):
    def test_generate_shard_and_merge_validates_as_index_pr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            assets_root = tmp_path / "user_assets"
            indexes_dir = tmp_path / "master" / "indexes"
            index_out = tmp_path / "master" / "index.json"

            make_valid_mrpack(assets_root / "alice/packs/starter.mrpack", pack_id="alice_starter", version="1.2.3")
            make_valid_png(assets_root / "alice/packs/starter.png")
            make_valid_glb(assets_root / "alice/models/cyber_bot.glb")
            (assets_root / "alice/models/cyber_bot.meta.json").write_text(
                json.dumps({
                    "name": "Cyber Bot",
                    "description": "Stylized robot.",
                    "version": "2.0.0",
                    "tags": ["robot", "scifi"],
                    "body_types": ["humanoid"],
                }),
                encoding="utf-8",
            )

            shard = generate_index.build_user_shard(
                assets_root=assets_root,
                username="alice",
                branch="user/alice",
                timestamp="2026-12-22T22:00:00Z",
            )
            self.assertEqual(len(shard["items"]), 2)
            by_id = {item["id"]: item for item in shard["items"]}

            pack = by_id["alice/packs/starter"]
            self.assertEqual(pack["category"], "pack")
            self.assertEqual(pack["version"], "1.2.3")
            self.assertEqual(pack["license"], "CC-BY-4.0")
            self.assertIn("/user/alice/assets/alice/packs/starter.mrpack", pack["download_url"])
            self.assertIn("/user/alice/assets/alice/packs/starter.png", pack["thumbnail_url"])
            self.assertEqual(len(pack["sha256"]), 64)

            model = by_id["alice/models/cyber_bot"]
            self.assertEqual(model["name"], "Cyber Bot")
            self.assertIsNone(model["license"])  # User omitted license -> allowed!
            self.assertEqual(model["tags"], ["robot", "scifi"])

            indexes_dir.mkdir(parents=True, exist_ok=True)
            (indexes_dir / "alice.json").write_text(json.dumps(shard, indent=2), encoding="utf-8")
            merged = generate_index.merge_shards(
                indexes_dir=indexes_dir,
                output_path=index_out,
                timestamp="2026-12-22T22:00:00Z",
            )
            self.assertEqual(len(merged["items"]), 2)

            # Validate index PR check passes cleanly on generated files.
            idx_res = vc.validate_index_pr(
                tmp_path / "master",
                [("M", "index.json"), ("A", "indexes/alice.json")],
            )
            self.assertTrue(idx_res.ok, f"Unexpected index validation errors: {idx_res.errors}")

    def test_expanded_categories_profile_and_authors_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            assets_root = tmp_path / "user_assets"
            indexes_dir = tmp_path / "master" / "indexes"
            index_out = tmp_path / "master" / "index.json"

            # Profile + expanded categories
            prof = assets_root / "alice/profile.json"
            prof.parent.mkdir(parents=True, exist_ok=True)
            prof.write_text(json.dumps({"display_name": "Alice Studio", "bio": "3D artist"}), encoding="utf-8")

            prefab = assets_root / "alice/prefabs/studio.mrprefab.json"
            prefab.parent.mkdir(parents=True, exist_ok=True)
            prefab.write_text(json.dumps({"prefab_id": "s1", "name": "Studio", "kind": "SceneLayout"}), encoding="utf-8")

            prop = assets_root / "alice/props/chair.mrprefab.json"
            prop.parent.mkdir(parents=True, exist_ok=True)
            prop.write_text(json.dumps({"prefab_id": "p1", "name": "Chair", "kind": "SceneLayout"}), encoding="utf-8")

            shader = assets_root / "alice/shaders/rim.gdshader"
            shader.parent.mkdir(parents=True, exist_ok=True)
            shader.write_text("shader_type spatial;\nvoid fragment() {}\n", encoding="utf-8")

            lut = assets_root / "alice/luts/warm.cube"
            lut.parent.mkdir(parents=True, exist_ok=True)
            lut.write_text("LUT_1D_SIZE 2\n0 0 0\n1 1 1\n", encoding="utf-8")

            theme = assets_root / "alice/themes/midnight.mrtheme.json"
            theme.parent.mkdir(parents=True, exist_ok=True)
            theme.write_text(json.dumps({"id": "midnight", "name": "Midnight"}), encoding="utf-8")

            hdr = assets_root / "alice/skyboxes/sunset.hdr"
            hdr.parent.mkdir(parents=True, exist_ok=True)
            hdr.write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n")

            wav = assets_root / "alice/audio/hello.wav"
            wav.parent.mkdir(parents=True, exist_ok=True)
            wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")

            entries = [
                ("A", "assets/alice/profile.json"),
                ("A", "assets/alice/prefabs/studio.mrprefab.json"),
                ("A", "assets/alice/props/chair.mrprefab.json"),
                ("A", "assets/alice/shaders/rim.gdshader"),
                ("A", "assets/alice/luts/warm.cube"),
                ("A", "assets/alice/themes/midnight.mrtheme.json"),
                ("A", "assets/alice/skyboxes/sunset.hdr"),
                ("A", "assets/alice/audio/hello.wav"),
            ]
            # Validate relative to a repo root containing assets/
            repo_mock = tmp_path / "repo_mock"
            os.symlink(assets_root, repo_mock / "assets") if False else None
            # Copy into repo_mock/assets without symlinks so validator symlink check stays happy
            import shutil
            shutil.copytree(assets_root, repo_mock / "assets")
            val_res = vc.validate_contribution(repo_mock, "alice", entries)
            self.assertTrue(val_res.ok, f"Unexpected validation errors: {val_res.errors}")

            shard = generate_index.build_user_shard(
                assets_root=assets_root,
                username="alice",
                branch="user/alice",
                timestamp="2026-12-23T12:00:00Z",
            )
            self.assertEqual(shard["display_name"], "Alice Studio")
            self.assertEqual(shard["item_count"], 7)
            by_id = {it["id"]: it for it in shard["items"]}
            self.assertEqual(by_id["alice/prefabs/studio"]["category"], "prefab")
            self.assertEqual(by_id["alice/prefabs/studio"]["subcategory"], "scene_layout")
            self.assertEqual(by_id["alice/props/chair"]["category"], "prop")
            self.assertEqual(by_id["alice/props/chair"]["subcategory"], "furniture")
            self.assertEqual(by_id["alice/shaders/rim"]["category"], "shader")
            self.assertEqual(by_id["alice/luts/warm"]["category"], "lut")
            self.assertEqual(by_id["alice/themes/midnight"]["category"], "theme")
            self.assertEqual(by_id["alice/skyboxes/sunset"]["category"], "skybox")
            self.assertEqual(by_id["alice/audio/hello"]["category"], "audio")

            indexes_dir.mkdir(parents=True, exist_ok=True)
            (indexes_dir / "alice.json").write_text(json.dumps(shard, indent=2), encoding="utf-8")
            merged = generate_index.merge_shards(
                indexes_dir=indexes_dir,
                output_path=index_out,
                timestamp="2026-12-23T12:00:00Z",
            )
            self.assertEqual(len(merged["authors"]), 1)
            self.assertEqual(merged["authors"][0]["display_name"], "Alice Studio")
            self.assertEqual(merged["authors"][0]["item_count"], 7)
            self.assertIn("/master/indexes/alice.json", merged["authors"][0]["shard_url"])
            self.assertEqual(merged["categories"]["prefab"], 1)
            self.assertEqual(merged["categories"]["prop"], 1)

            idx_res = vc.validate_index_pr(
                tmp_path / "master",
                [("M", "index.json"), ("A", "indexes/alice.json")],
            )
            self.assertTrue(idx_res.ok, f"Unexpected index validation errors: {idx_res.errors}")

    def test_auto_infers_pack_dependencies_for_scenes_and_prefabs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            assets_root = tmp_path / "user_assets"
            indexes_dir = tmp_path / "master" / "indexes"
            index_out = tmp_path / "master" / "index.json"

            make_valid_mrpack(assets_root / "alice/packs/starter.mrpack", pack_id="builtin_starter", version="1.0.0")
            demo = assets_root / "alice/scenes/demo.mrender"
            demo.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(demo, "w") as zf:
                zf.writestr("project.json", json.dumps({
                    "character_tracks": [{"pack_id": "builtin_starter"}]
                }))

            pose = assets_root / "alice/prefabs/wave.mrprefab.json"
            pose.parent.mkdir(parents=True, exist_ok=True)
            pose.write_text(json.dumps({
                "prefab_id": "wave",
                "name": "Wave",
                "kind": "CharacterPosePreset",
                "character_pose": {"animation_id": "builtin_starter/emote:wave_hello"},
            }), encoding="utf-8")

            shard = generate_index.build_user_shard(assets_root, "alice", "user/alice", timestamp="2026-12-23T12:00:00Z")
            indexes_dir.mkdir(parents=True, exist_ok=True)
            (indexes_dir / "alice.json").write_text(json.dumps(shard, indent=2), encoding="utf-8")
            merged = generate_index.merge_shards(indexes_dir, index_out, timestamp="2026-12-23T12:00:00Z")
            by_id = {it["id"]: it for it in merged["items"]}

            self.assertEqual(by_id["alice/scenes/demo"]["dependencies"], ["alice/packs/starter"])
            self.assertEqual(by_id["alice/prefabs/wave"]["dependencies"], ["alice/packs/starter"])
            self.assertNotIn("_inferred_pack_ids", by_id["alice/scenes/demo"])

    def test_nsfw_marking_schema_v2_stats_and_deterministic_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            assets_root = tmp_path / "user_assets"
            indexes_dir = tmp_path / "master" / "indexes"
            index_out = tmp_path / "master" / "index.json"

            make_valid_glb(assets_root / "alice/models/sfw.glb")
            make_valid_glb(assets_root / "alice/models/explicit.glb")
            (assets_root / "alice/models/explicit.meta.json").write_text(
                json.dumps({"name": "Mature Model", "nsfw": True, "content_warnings": ["nudity"]}),
                encoding="utf-8",
            )
            make_valid_glb(assets_root / "alice/models/tagged.glb")
            (assets_root / "alice/models/tagged.meta.json").write_text(
                json.dumps({"name": "Tagged 18+", "tags": ["18+"]}),
                encoding="utf-8",
            )

            shard1 = generate_index.build_user_shard(
                assets_root, "alice", "user/alice", timestamp="2026-12-23T10:00:00Z"
            )
            self.assertEqual(shard1["schema_version"], 2)
            self.assertEqual(shard1["nsfw_count"], 2)

            # Rebuild at later timestamp with previous_shard -> unchanged items preserve old timestamp!
            shard2 = generate_index.build_user_shard(
                assets_root,
                "alice",
                "user/alice",
                timestamp="2026-12-24T20:00:00Z",
                previous_shard=shard1,
            )
            by_id = {it["id"]: it for it in shard2["items"]}
            self.assertEqual(by_id["alice/models/sfw"]["updated_utc"], "2026-12-23T10:00:00Z")
            self.assertFalse(by_id["alice/models/sfw"]["nsfw"])
            self.assertTrue(by_id["alice/models/explicit"]["nsfw"])
            self.assertEqual(by_id["alice/models/explicit"]["content_warnings"], ["nudity"])
            self.assertTrue(by_id["alice/models/tagged"]["nsfw"])  # auto-marked from tag "18+"

            indexes_dir.mkdir(parents=True, exist_ok=True)
            (indexes_dir / "alice.json").write_text(json.dumps(shard2, indent=2), encoding="utf-8")
            merged = generate_index.merge_shards(indexes_dir, index_out, timestamp="2026-12-24T20:00:00Z")
            self.assertEqual(merged["schema_version"], 2)
            self.assertEqual(merged["stats"]["total_items"], 3)
            self.assertEqual(merged["stats"]["nsfw_items"], 2)
            self.assertEqual(merged["authors"][0]["nsfw_count"], 2)

            idx_res = vc.validate_index_pr(
                tmp_path / "master",
                [("M", "index.json"), ("A", "indexes/alice.json")],
            )
            self.assertTrue(idx_res.ok, f"Unexpected errors: {idx_res.errors}")


if __name__ == "__main__":
    unittest.main()
