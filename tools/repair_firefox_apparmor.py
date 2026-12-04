#!/usr/bin/env python3
"""Preview or apply upstream's Firefox AppArmor attachment correction."""
import argparse
from datetime import datetime, timezone
import difflib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

# https://gitlab.com/apparmor/apparmor/-/merge_requests/2184
BROKEN = '/{usr/lib/firefox{,-esr,-beta,-devedition,-nightly},opt/firefox}/firefox{,-esr,-bin}'
FIXED = '/{usr/lib,opt}/firefox{,-esr,-beta,-devedition,-nightly}/firefox{,-esr,-bin}'
PROFILE = Path('/etc/apparmor.d/firefox')


def corrected(text):
    if text.count(BROKEN) == 1 and FIXED not in text:
        return text.replace(BROKEN, FIXED, 1)
    if FIXED in text and BROKEN not in text:
        return text
    raise ValueError('Unrecognized Firefox profile; leaving it unchanged for manual review.')


def apply(profile=PROFILE, backup_dir=Path('/var/backups/galinia/apparmor')):
    original = profile.read_text()
    replacement = corrected(original)
    if replacement == original:
        print('Firefox attachment already corrected; no files changed.')
        return
    parser = '/usr/sbin/apparmor_parser'
    with tempfile.NamedTemporaryFile(mode='w', dir=profile.parent, prefix='.galinia-firefox-', delete=False) as temp:
        temporary = Path(temp.name)
        temp.write(replacement)
    try:
        subprocess.run([parser, '--skip-kernel-load', '--skip-cache', str(temporary)], check=True)
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / ('firefox-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        shutil.copy2(profile, backup)
        os.chmod(temporary, profile.stat().st_mode & 0o777)
        os.replace(temporary, profile)
        try:
            subprocess.run([parser, '--replace', '--skip-cache', str(profile)], check=True)
        except (OSError, subprocess.SubprocessError):
            shutil.copy2(backup, profile)
            subprocess.run([parser, '--replace', '--skip-cache', str(profile)], check=False)
            raise
        print('Firefox attachment corrected and reloaded. Backup:', backup)
        print('Existing Firefox processes are unchanged; test a fresh process before restarting your browser.')
    finally:
        temporary.unlink(missing_ok=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--apply', action='store_true', help='requires root; validates, backs up and reloads the profile')
    args = cli.parse_args()
    if args.apply:
        if os.geteuid() != 0:
            cli.error('--apply requires root from a normal terminal')
        apply()
    else:
        before = PROFILE.read_text()
        after = corrected(before)
        print(''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                          fromfile=str(PROFILE), tofile=str(PROFILE) + ' (proposed)')), end='')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
