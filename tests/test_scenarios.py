# Copyright (C) 2026 fierman
# SPDX-License-Identifier: GPL-3.0-only
"""Scenario creation/removal test on an isolated copy of the game.

Assertions are relative to the copied game state, which may already contain
custom scenarios created by the user.

Large files are hard-linked into a temporary folder; the three shared files
that scenarios modify are real copies. All writes use atomic replacement, so
the installed game is never modified.

Run: python -m unittest discover tests
"""

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scene_io import GameContext, SceneFile  # noqa: E402
from scene_model import SceneModel  # noqa: E402
from scenarios import ROWS_PER_PAGE, SHARED_FILES, ScenarioManager  # noqa: E402


def custom_room(mgr, sel):
    """True when a custom page of the mission select scene `sel` has room for
    another scenario (the copied game may already hold scenarios)."""
    lists = next(sel.sc.read(p) for p in sel.mb if sel.script_class(p) == "Mission_Select_Manager_CS")
    pages = mgr._custom_pages(sel, [r["m_PathID"] for r in lists["missionLists"]])
    return any(sum(1 for r in mgr._rows(sel, g) if sel.go[r]["m_IsActive"]) < ROWS_PER_PAGE for g in pages)


def custom_pages_needed(mgr, sel):
    """(custom pages, pages needed for their active rows) of `sel`."""
    lists = next(sel.sc.read(p) for p in sel.mb if sel.script_class(p) == "Mission_Select_Manager_CS")
    pages = mgr._custom_pages(sel, [r["m_PathID"] for r in lists["missionLists"]])
    rows = sum(1 for g in pages for r in mgr._rows(sel, g) if sel.go[r]["m_IsActive"])
    return len(pages), max(1, -(-rows // ROWS_PER_PAGE))

from gamepath import GAME  # noqa: E402


def mirror_game(dst):
    data_name = next(d for d in os.listdir(GAME) if d.endswith("_Data"))
    os.link(os.path.join(GAME, "GameAssembly.dll"), os.path.join(dst, "GameAssembly.dll"))
    src_data = os.path.join(GAME, data_name)
    for root, dirs, files in os.walk(src_data):
        rel = os.path.relpath(root, src_data)
        out = os.path.join(dst, data_name, rel)
        os.makedirs(out, exist_ok=True)
        for f in files:
            if rel == "." and f in SHARED_FILES:
                shutil.copy2(os.path.join(root, f), os.path.join(out, f))
            else:
                os.link(os.path.join(root, f), os.path.join(out, f))
    return os.path.join(dst, data_name)


def remove_tree(path, attempts=10):
    """Delete a folder, retrying while another process (for example a virus
    scanner) briefly holds a freshly written file open."""
    for _ in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.5)
    shutil.rmtree(path, ignore_errors=True)


@unittest.skipUnless(os.path.isdir(GAME), "game not installed")
class ScenarioTest(unittest.TestCase):
    def test_create_and_remove(self):
        tmp = tempfile.mkdtemp(dir=os.path.dirname(GAME))
        self.addCleanup(remove_tree, tmp)
        if True:
            game = os.path.join(tmp, "game")
            os.makedirs(game)
            data = mirror_game(game)
            originals = {}
            for n in SHARED_FILES:
                with open(os.path.join(data, n), "rb") as f:
                    originals[n] = f.read()
            ctx = GameContext(game)
            base = len(ctx.scene_names)
            sel0 = SceneModel(ctx, 2)
            lists0 = sel0.sc.read(next(p for p in sel0.mb if sel0.script_class(p) == "Mission_Select_Manager_CS"))["missionLists"]
            pages0 = len(lists0)
            mgr = ScenarioManager(ctx, os.path.join(tmp, "backups"))
            has_custom_page = custom_room(mgr, sel0)
            src_pid = next(p for p, d in mgr.missions() if d["Battle_Scene_Name"] == "10_Urban_Area_Close_Combat_Basic")

            menu_idx, battle_idx = mgr.create(src_pid, "My First Battle", "Destroy everything.")
            self.assertEqual((menu_idx, battle_idx), (base, base + 1))
            self.assertEqual(len(ctx.scene_names), base + 2)
            self.assertTrue(ctx.scene_names[battle_idx].endswith("/90_My_First_Battle.unity"))
            for i in (menu_idx, battle_idx):
                self.assertTrue(os.path.exists(os.path.join(data, f"level{i}")))
                self.assertTrue(os.path.exists(os.path.join(data, f"sharedassets{i}.assets")))
            found = mgr.mission_for_scene("90_My_First_Battle")
            self.assertIsNotNone(found)
            self.assertEqual(found[1]["Menu_Scene_Name"], "90_My_First_Battle_Menu")
            self.assertEqual(found[1]["Scene_Title"], "My First Battle")

            menu = SceneFile(ctx, ctx.scene_path(menu_idx))
            mm = next(p for p in menu.all_pids() if menu.type_name(p) == "MonoBehaviour"
                      and menu.script_class(p) == "Menu_Scene_Manager_CS")
            self.assertEqual(menu.read(mm)["sceneProp"]["m_PathID"], found[0])

            sel = SceneModel(ctx, 2)
            mgr_mb = next(p for p in sel.mb if sel.script_class(p) == "Mission_Select_Manager_CS")
            pages = sel.sc.read(mgr_mb)["missionLists"]
            self.assertEqual(len(pages), pages0 + (0 if has_custom_page else 1),
                             "a new scenario joins an existing custom page")
            rows = [p for p in sel.mb if sel.script_class(p) == "Mission_Select_Button_CS"
                    and sel.active(sel.sc.read(p, head_only=True)["m_GameObject"]["m_PathID"])]
            props = [sel.sc.read(p)["sceneProp"]["m_PathID"] for p in rows]
            self.assertIn(found[0], props)

            battle = SceneModel(ctx, battle_idx)
            self.assertTrue(battle.spawns)

            room = custom_room(mgr, sel)
            mgr.create(src_pid, "My First Battle", "Second one.")
            self.assertEqual(len(ctx.scene_names), base + 4)
            sel = SceneModel(ctx, 2)
            pages2 = sel.sc.read(next(p for p in sel.mb if sel.script_class(p) == "Mission_Select_Manager_CS"))["missionLists"]
            self.assertEqual(len(pages2), len(pages) + (0 if room else 1),
                             "second scenario goes on the same custom page while it has room")

            mgr.set_mission_text("90_My_First_Battle", title="Renamed", briefing="New text")
            self.assertEqual(mgr.mission_for_scene("90_My_First_Battle")[1]["Scene_Title"], "Renamed")

            mgr.remove_all()
            self.assertEqual(len(ctx.scene_names), base)
            for n in SHARED_FILES:
                with open(os.path.join(data, n), "rb") as f:
                    self.assertEqual(f.read(), originals[n], n)
            self.assertFalse(os.path.exists(os.path.join(data, f"level{base}")))
            self.assertFalse(os.path.exists(os.path.join(data, f"sharedassets{base + 3}.assets")))

    def test_game_update_sets_backups_aside(self):
        tmp = tempfile.mkdtemp(dir=os.path.dirname(GAME))
        self.addCleanup(remove_tree, tmp)
        game = os.path.join(tmp, "game")
        os.makedirs(game)
        data = mirror_game(game)
        ctx = GameContext(game)
        base = len(ctx.scene_names)
        bdir = os.path.join(tmp, "backups")
        mgr = ScenarioManager(ctx, bdir)
        self.assertIsNone(mgr.check_game_update(), "fresh installation: nothing to report")
        src = next(p for p, d in mgr.missions() if d["Battle_Scene_Name"] == "10_Urban_Area_Close_Combat_Basic")
        mgr.create(src, "Before Update", "Text.")
        self.assertIsNone(mgr.check_game_update())
        # simulate a game update: original shared files back, new game fingerprint
        for n in SHARED_FILES:
            with open(os.path.join(bdir, "shared", n + ".orig"), "rb") as f:
                raw = f.read()
            os.remove(os.path.join(data, n))
            with open(os.path.join(data, n), "wb") as f:
                f.write(raw)
        with open(os.path.join(bdir, "game.json"), "w", encoding="utf-8") as f:
            f.write('{"metadata_sha256": "older-version"}')
        ctx.reload_build_settings()
        report = ScenarioManager(ctx, bdir).check_game_update()
        self.assertEqual(report["orphaned"], ["Before Update"])
        self.assertTrue(report["archive"] and os.path.isdir(os.path.join(report["archive"], "shared")))
        self.assertFalse(os.path.exists(os.path.join(bdir, "shared", "globalgamemanagers.orig")))
        self.assertEqual(sorted(report["leftovers"]),
                         sorted([f"level{base}", f"level{base + 1}", f"sharedassets{base}.assets",
                                 f"sharedassets{base + 1}.assets"]))
        mgr2 = ScenarioManager(ctx, bdir)
        self.assertEqual(mgr2.custom, [])
        done = mgr2.delete_leftovers(report["leftovers"])
        self.assertEqual(len(done), 4)
        self.assertFalse(os.path.exists(os.path.join(data, f"level{base}")))
        self.assertTrue(os.path.exists(os.path.join(data, f"level{base - 1}")), "game scenes untouched")
        self.assertIsNone(ScenarioManager(ctx, bdir).check_game_update(), "reported only once")


@unittest.skipUnless(os.path.isdir(GAME), "game not installed")
class TwoEditorCopiesTest(unittest.TestCase):
    """The installed program and the source version keep separate manifests for
    the same game; each must recognise the other's scenarios and remove only
    what it can remove consistently."""

    def test_adopt_and_remove(self):
        tmp = tempfile.mkdtemp(dir=os.path.dirname(GAME))
        self.addCleanup(remove_tree, tmp)
        game = os.path.join(tmp, "game")
        os.makedirs(game)
        data = mirror_game(game)
        ctx = GameContext(game)
        a = ScenarioManager(ctx, os.path.join(tmp, "copy_a"))
        b = ScenarioManager(ctx, os.path.join(tmp, "copy_b"))
        for m in (a, b):
            m.check_game_update()
        existing = set(a.adopt_unknown()) | set(b.adopt_unknown())
        src = next(p for p, d in a.missions() if d["Battle_Scene_Name"] == "10_Urban_Area_Close_Combat_Basic")
        a.create(src, "Alpha", "made by copy A")
        b.create(src, "Beta", "made by copy B")

        select = SceneModel(ctx, 2, terrain=None)
        have, needed = custom_pages_needed(a, select)
        self.assertEqual(have, needed, "both copies share the custom pages")
        self.assertEqual(a.consolidate_pages(), 0)
        self.assertEqual(a.adopt_unknown(), ["Beta"])
        self.assertEqual(b.adopt_unknown(), ["Alpha"])
        self.assertEqual(b.adopt_unknown(), [])
        alpha = next(s for s in b.custom if s["title"] == "Alpha")
        self.assertEqual(alpha["source"], "Urban_Area_Close_Combat_Basic")

        removed, kept = b.removable()
        self.assertEqual([s["title"] for s in removed], ["Beta"])
        self.assertEqual({s["title"] for s in kept}, existing | {"Alpha"})
        self.assertEqual(set(b.remove_all()), existing | {"Alpha"})
        ctx.reload_build_settings()
        for i in range(len(ctx.scene_names)):
            self.assertTrue(os.path.exists(os.path.join(data, f"level{i}")), f"level{i} is registered")
        self.assertIsNotNone(a.mission_for_scene("90_Alpha"))
        self.assertIsNone(a.mission_for_scene("90_Beta"))

        self.assertIsNone(a.check_game_update(), "a removal by the other copy is not a game update")
        self.assertEqual({s["title"] for s in a.custom}, existing | {"Alpha"})
        self.assertTrue(a.has_changes(), "copy A keeps its backups of the shared files")
        self.assertEqual(set(a.remove_all()), existing)
        ctx.reload_build_settings()
        self.assertIsNone(a.mission_for_scene("90_Alpha"))
        for i in range(len(ctx.scene_names)):
            self.assertTrue(os.path.exists(os.path.join(data, f"level{i}")), f"level{i} is registered")


@unittest.skipUnless(os.path.isdir(GAME), "game not installed")
class LeftoverFilesTest(unittest.TestCase):
    def test_new_scenario_replaces_leftover_files(self):
        """A new scenario at the scene index of a removed one replaces the
        leftover files; a file linked to them stays unchanged."""
        tmp = tempfile.mkdtemp(dir=os.path.dirname(GAME))
        self.addCleanup(remove_tree, tmp)
        game = os.path.join(tmp, "game")
        os.makedirs(game)
        data = mirror_game(game)
        ctx = GameContext(game)
        base = len(ctx.scene_names)
        outside = os.path.join(tmp, "outside.bin")
        with open(outside, "wb") as f:
            f.write(b"leftover")
        for i in (base, base + 1):
            for name in (f"level{i}", f"sharedassets{i}.assets"):
                path = os.path.join(data, name)
                if os.path.exists(path):
                    os.remove(path)
                os.link(outside, path)
        mgr = ScenarioManager(ctx, os.path.join(tmp, "backups"))
        src = next(p for p, d in mgr.missions() if d["Battle_Scene_Name"] == "10_Urban_Area_Close_Combat_Basic")
        self.assertEqual(mgr.create(src, "Leftover", "x"), (base, base + 1))
        with open(outside, "rb") as f:
            self.assertEqual(f.read(), b"leftover")


if __name__ == "__main__":
    unittest.main()
