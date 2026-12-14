"""Run with python -B -m unittest discover -s tools."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ik


class HarnessTest(unittest.TestCase):
    def test_live_contract(self):
        root = ik.task_docs_root()
        if not (root / ik.TRACKER).is_file():
            self.skipTest("Set IK_TASK_DOCS_ROOT for the private project tracker contract")
        tasks = ik.catalog(root)
        self.assertTrue(tasks)
        for key in tasks:
            self.assertIn(key, ik.context(key, tasks, root))
        self.assertIn("재열람 추론 0회", ik.context("WEB-01-06", tasks, root))
        mixed = ik.context("WEB-07-19", tasks, root)
        self.assertIn("#personal-import", mixed)
        self.assertNotIn("WEB-05-07", tasks["WEB-07-19"]["deps"])
        self.assertEqual(list(ik.questions("Q31~34·39~41")), ["Q31", "Q32", "Q33", "Q34", "Q39", "Q40", "Q41"])

    def test_catalog_with_local_task_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docs = root / "docs"
            docs.mkdir()
            (docs / "web-development-tracker.md").write_text(
                '| <a id="web-01-06"></a>WEB-01-06 [Saved edition](web-implementation-plan.md#saved-edition) '
                '| K | spec | reference | — | Q31 replay | planned | 미실시 |\n', encoding="utf-8")
            (docs / "web-implementation-plan.md").write_text(
                '<a id="saved-edition"></a>\nA synthetic saved edition must retain its source on replay.\n', encoding="utf-8")
            (docs / "web-analysis-responses.md").write_text('| Q31 | Synthetic replay |\n', encoding="utf-8")
            with patch.dict(os.environ, IK_TASK_DOCS_ROOT=str(root)):
                self.assertEqual(ik.task_docs_root(), root.resolve())
                tasks = ik.catalog(ik.task_docs_root())
                self.assertIn("Synthetic replay", ik.context("WEB-01-06", tasks, root))

    def test_no_false_green(self):
        for output in ("# pass 0", "3 passed, 1 skipped", "# pass 3\n# skipped 1"):
            self.assertTrue(ik.summary(0, output).startswith("INCOMPLETE"))
        self.assertEqual(ik.summary(0, "# pass 12\n# skipped 0"), "PASS 12")

    def test_selection(self):
        roots = {"K": Path("k"), "A": Path("a")}

        def steps(*paths):
            return [j[0] for j in ik.plan(roots, "WEB-01-06", paths)]

        self.assertEqual(steps(ik.WEB + "src/x"), ["web", "web-check", "web-build", "edge"])
        self.assertIn("desktop", steps(ik.SHARED + "client.ts"))
        self.assertIn("api", steps(ik.SAMPLE))
        self.assertEqual(list(ik.plan(roots, "WEB-07-19", [])), [])
        with self.assertRaises(ValueError):
            steps("K:file-from-doc.py")

    def test_failure_is_short_and_stops_run(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ik, "STATE", Path(tmp)/"test.json"):
            state = {}
            fail = [sys.executable, "-c", "print('trace\\n'*1000+'AssertionError: mismatch');exit(3)"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = ik.verify([("unit", tmp, fail), ("skip", tmp, fail)], state, "abc")
            self.assertNotEqual(code, 0)
            self.assertIn("mismatch", out.getvalue())
            self.assertLess(len(out.getvalue()), 500)
            self.assertEqual(len(state["results"]), 1)
            self.assertNotIn("mismatch", ik.STATE.read_text())

    def test_real_git_boundary_and_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            k, a = root/"Kitchen", root/"Analyst"
            for folder in (k, a):
                folder.mkdir()
                ik.git(folder, "init", "-q")
                (folder/"old file").write_text("v1")
                ik.git(folder, "add", ".")
                self.commit(folder)
            user = a/"old file"
            user.write_text("already dirty")
            (a/"other file").write_text("untracked before start")
            tasks = {key: dict(status="planned", title="Synthetic task", goal="Synthetic acceptance",
                               refs="spec", plan=["test"], deps=[]) for key in ("WEB-01-06", "WEB-01-03")}
            with (patch.object(ik, "ROOT", k), patch.object(ik, "STATE", k/".git/ik.json"),
                  patch.dict(os.environ, IK_ANALYST=str(a)), patch.object(ik, "catalog", return_value=tasks),
                  patch.object(ik, "context", return_value="task"), contextlib.redirect_stdout(io.StringIO()) as out):
                ik.main(["context", "WEB-01-06", "--start"])
                with self.assertRaises(ValueError):
                    ik.main(["context", "WEB-01-06", "--start"])
                self.assertEqual(ik.main(["check"]), 0)
                self.assertEqual(ik.main(["handoff", "--next", "WEB-01-03"]), 0)
                self.assertIn("미실시", out.getvalue())
                code = a/"apps/web/src/new view.svelte"
                code.parent.mkdir(parents=True)
                code.write_text("v1")
                self.assertEqual(ik.main(["check"]), 0)
                self.assertEqual(ik.main(["verify", "--plan"]), 0)
                self.assertNotIn("tested", ik.STATE.read_text())
                with patch.object(ik, "plan", return_value=[("work", a, [sys.executable, "-V"])]):
                    self.assertEqual(ik.main(["verify"]), 0)
                ik.git(a, "add", "--", "apps")
                self.commit(a)
                self.assertEqual(ik.main(["handoff"]), 0)
                self.assertNotIn("재검증", out.getvalue())
                code.write_text("v2")
                self.assertEqual(ik.main(["handoff"]), 0)
                self.assertIn("재검증", out.getvalue())
                user.write_text("changed since start")
                stray = a/"outside"
                stray.write_text("new")
                ik.git(a, "add", "outside")
                self.assertEqual(ik.main(["check"]), 1)
                self.assertIn("기존 변경과 겹침", out.getvalue())
                self.assertIn("범위 밖", out.getvalue())
                self.assertEqual(ik.main(["verify"]), 1)

    @staticmethod
    def commit(folder):
        ik.git(folder, "-c", "user.email=ik@example.org", "-c", "user.name=IK",
               "-c", "commit.gpgsign=false", "commit", "-qm", "sample")


if __name__ == "__main__":
    unittest.main()
