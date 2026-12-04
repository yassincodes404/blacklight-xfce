"""Meaningful shell integration and static blur regression checks."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import install


class Identity(unittest.TestCase):
    def test_prompt_merge_preserves_personal_setup_and_is_idempotent(self):
        personal='alias useful="echo keep"\nexport PERSONAL=keep\n'
        incoming='source "$HOME/.config/galinia/bash-prompt.sh"\n'
        merged=install.merged_bashrc(personal,incoming)
        self.assertIn(personal,merged)
        self.assertEqual(install.merged_bashrc(merged,incoming),merged)
        with self.assertRaises(ValueError):install.merged_bashrc('# BEGIN GALINIA PROMPT\n',incoming)

    def test_prompt_keeps_existing_hooks_and_marks_failed_commands(self):
        script=ROOT/'home/.config/galinia/bash-prompt.sh'
        code='PROMPT_COMMAND=("existing_hook"); source "$1"; source "$1"; false; _galinia_prompt; [[ "$PS1" == *"[1]"* ]] || exit 2; [[ "${PROMPT_COMMAND[*]}" == "_galinia_prompt existing_hook" ]] || exit 3'
        result=subprocess.run(['bash','--noprofile','--norc','-ic',code,'bash',str(script)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_gaussian_backdrop_is_smooth_and_has_the_requested_size(self):
        try:
            from PIL import Image,ImageStat
        except ImportError:self.skipTest('Pillow is required by the desktop baseline')
        spec=importlib.util.spec_from_file_location('appearance',ROOT/'home/.local/share/galinia/appearance.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        source=Image.new('RGB',(128,128));source.putdata([(255,255,255) if (x//8+y//8)%2 else (0,0,0) for y in range(128) for x in range(128)])
        blurred=module.blurred_backdrop(source,(256,144))
        self.assertEqual(blurred.size,(256,144));self.assertEqual(blurred.mode,'RGB')
        self.assertLess(ImageStat.Stat(blurred).var[0],ImageStat.Stat(source).var[0]/5)
