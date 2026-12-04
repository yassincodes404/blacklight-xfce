"""Only the known upstream attachment defect may be repaired; failed loads roll back."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import repair_firefox_apparmor as repair


class FirefoxAppArmorTests(unittest.TestCase):
    def test_correction_preserves_local_policy_and_is_idempotent(self):
        original = 'profile firefox ' + repair.BROKEN + ' {\n userns,\n include if exists <local/firefox>\n}\n'
        result = repair.corrected(original)
        self.assertEqual(result.replace(repair.FIXED, repair.BROKEN), original)
        self.assertEqual(repair.corrected(result), result)

    def test_unknown_or_ambiguous_policy_is_not_rewritten(self):
        for text in ['profile custom /some/firefox { }', repair.BROKEN * 2, repair.BROKEN + repair.FIXED]:
            with self.assertRaises(ValueError):
                repair.corrected(text)

    def test_failed_load_restores_original_file_and_keeps_backup(self):
        with tempfile.TemporaryDirectory() as root:
            profile = Path(root) / 'firefox'; backup = Path(root) / 'backups'
            original = 'profile firefox ' + repair.BROKEN + ' { userns, }\n'
            profile.write_text(original)
            with patch.object(repair.subprocess, 'run', side_effect=[None, subprocess.CalledProcessError(1, 'parser'), None]):
                with self.assertRaises(subprocess.CalledProcessError):
                    repair.apply(profile, backup)
            self.assertEqual(profile.read_text(), original)
            self.assertEqual(next(backup.iterdir()).read_text(), original)
            self.assertEqual(list(Path(root).glob('.galinia-firefox-*')), [])
