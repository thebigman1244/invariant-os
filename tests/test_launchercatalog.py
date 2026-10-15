from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from launchercatalog import catalog, search
from core import ACTIONS
from workspaces import DEFAULT_WORKSPACES

class LauncherCatalogTests(unittest.TestCase):
    def test_catalog_contains_all_fixed_actions(self):
        entries = catalog({})
        self.assertEqual({e.key for e in entries}, {a.key for a in ACTIONS})

    def test_workspace_keeps_fixed_targets(self):
        entry = next(e for e in catalog(DEFAULT_WORKSPACES) if e.key == "workspace:Develop")
        self.assertEqual(entry.targets, ("terminal", "editor", "browser"))

    def test_query_matches_description(self):
        self.assertIn("audio", [e.key for e in search(catalog({}), "MICROPHONE")])

    def test_exact_title_ranks_first(self):
        self.assertEqual(search(catalog({}), "Invariant Terminal")[0].key, "terminal")

    def test_no_match(self):
        self.assertEqual(search(catalog({}), "does-not-exist-98877"), [])

    def test_all_words_required(self):
        self.assertEqual([e.key for e in search(catalog({}), "terminal monitor")], ["htop"])

    def test_invalid_workspace_rejected(self):
        with self.assertRaises(ValueError): catalog({"Bad": ["run arbitrary"]})

    def test_search_does_not_execute_shell(self):
        self.assertEqual(search(catalog({}), "$(echo hi); rm -rf"), [])

    def test_nontext_search_rejected(self):
        with self.assertRaises(ValueError): search(catalog({}), 42)

    def test_center_and_notes_accessible(self):
        self.assertIn("notes", [e.key for e in search(catalog({}), "session kit")])
        self.assertIn("center", [e.key for e in search(catalog({}), "Invariant Center")])
