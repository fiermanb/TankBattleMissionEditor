# Copyright (C) 2026 fierman
# SPDX-License-Identifier: GPL-3.0-only
"""Round-trip tests for scene_io against the installed game.

Run: python -m unittest discover tests
Set TBC_GAME to the game folder if it is not at the default location.
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import UnityPy  # noqa: E402

from scene_io import GameContext, SceneFile  # noqa: E402

from gamepath import GAME  # noqa: E402
SCENES = (12, 40, 4)


@unittest.skipUnless(os.path.isdir(GAME), "game not installed")
class SceneIoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = GameContext(GAME)

    def test_unchanged_build_is_identical(self):
        for i in SCENES:
            sc = SceneFile(self.ctx, self.ctx.scene_path(i))
            self.assertEqual(sc.build(), sc.raw, f"level{i}")

    def test_builtin_and_script_reserialize_exactly(self):
        sc = SceneFile(self.ctx, self.ctx.scene_path(12))
        n = 0
        for pid in sc.all_pids():
            t = sc.type_name(pid)
            if t in ("Transform", "GameObject") or (t == "MonoBehaviour" and sc.script_class(pid)):
                sc.read(pid)
                self.assertEqual(sc.serialize(pid), sc.objects[pid].get_raw_data(), f"{t} {pid}")
                n += 1
        self.assertGreater(n, 1000)

    def test_changed_script_layout_is_refused(self):
        from scene_io import LayoutMismatch
        for mode in ("hash", "size"):
            ctx = GameContext(GAME)
            ctx.generator, ctx._node_cache = None, {}
            key = next(k for k in ctx.layouts if k.endswith("Event_Controller_CS"))
            if mode == "hash":
                ctx.changed_scripts = {key}
                self.assertTrue(ctx.verify_layouts)
            else:
                ctx.layouts[key] = [row for row in ctx.layouts[key] if row[2] != "Trigger_Time"]
            sc = SceneFile(ctx, ctx.scene_path(12))
            ev = next(p for p in sc.all_pids() if sc.type_name(p) == "MonoBehaviour"
                      and sc.script_class(p) == "Event_Controller_CS")
            with self.assertRaises(LayoutMismatch, msg=mode):
                sc.read(ev)

    def test_modify_and_clone_reload(self):
        sc = SceneFile(self.ctx, self.ctx.scene_path(12))
        tr = next(p for p in sc.all_pids() if sc.type_name(p) == "Transform")
        d = sc.read(tr)
        d["m_LocalPosition"]["x"] = 1234.5
        sc.write(tr, d)
        clone = sc.add_object(tr, copy.deepcopy(d))
        out = sc.build()
        env = UnityPy.load(out)
        sf = next(iter(env.files.values()))
        self.assertEqual(len(sf.objects), len(sc.objects) + 1)
        self.assertEqual(sf.objects[tr].read_typetree()["m_LocalPosition"]["x"], 1234.5)
        self.assertEqual(sf.objects[clone].read_typetree()["m_LocalPosition"]["x"], 1234.5)
        for pid, o in sc.objects.items():
            if pid != tr:
                self.assertEqual(sf.objects[pid].get_raw_data(), o.get_raw_data())
        self.assertEqual(sf.header.data_offset % 16, 0)

    def test_external_follows_the_file_on_disk(self):
        """A file written after it was read (for example a new scenario at the
        index of a removed one) is read again."""
        import shutil
        import tempfile
        from test_scenarios import mirror_game, remove_tree
        tmp = tempfile.mkdtemp(dir=os.path.dirname(GAME))
        self.addCleanup(remove_tree, tmp)
        game = os.path.join(tmp, "game")
        os.makedirs(game)
        mirror_game(game)
        ctx = GameContext(game)
        first = ctx.external("sharedassets5.assets")
        self.assertIs(ctx.external("sharedassets5.assets"), first)
        path = os.path.join(ctx.data_dir, "sharedassets5.assets")
        shutil.copyfile(os.path.join(ctx.data_dir, "sharedassets2.assets"), path + ".tmp")
        os.replace(path + ".tmp", path)
        again = ctx.external("sharedassets5.assets")
        self.assertIsNot(again, first)
        self.assertEqual(set(again.objects), set(ctx.external("sharedassets2.assets").objects))


if __name__ == "__main__":
    unittest.main()
