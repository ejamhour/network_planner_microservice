import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cisei_planning_sdk_v2.project import Project


class PlacementFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "scenario.toml").write_text('[files]\nantenna_placements="antenna_placements.toml"')
        self.source = self.root / "antenna_placements.toml"
        self.backup = self.root / "backups" / self.source.name
        self.original = b'# Original\r\n[placements.radio]\r\nazimuth_deg=90\r\n'
        self.source.write_bytes(self.original)
        self.edit = '[placements.radio]\nazimuth_deg=120\n'

    def reopen(self):
        return Project(self.root, "id", "", "", "", True, "", None)

    def test_reopen_edit_restore_and_repeat(self):
        project = self.reopen()
        project.update_placement_source(self.original.decode())
        self.assertFalse(self.backup.exists())
        project.update_placement_source(self.edit)
        self.reopen().update_placement_source(self.edit.replace('120', '180'))
        self.assertIn('180', self.source.read_text())
        self.assertEqual(self.backup.read_bytes(), self.original)
        self.reopen().restore_placement_source()
        self.assertEqual(self.source.read_bytes(), self.original)
        self.reopen().update_placement_source(self.edit)
        self.assertEqual(self.backup.read_bytes(), self.original)

    def test_failed_backup_preserves_source(self):
        with patch("cisei_planning_sdk_v2.placement_files.os.link", side_effect=OSError):
            with self.assertRaises(OSError):
                self.reopen().update_placement_source(self.edit)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertFalse(self.backup.exists())

    def test_existing_backup_wins(self):
        self.backup.parent.mkdir()
        self.backup.write_text(self.edit)
        self.reopen().update_placement_source(self.edit.replace('120', '240'))
        self.assertEqual(self.backup.read_text(), self.edit)
