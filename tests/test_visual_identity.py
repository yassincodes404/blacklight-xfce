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

    def test_native_dialog_user_style_wins_over_application_resets(self):
        try:
            import gi
            gi.require_version('Gtk','3.0'); gi.require_version('Xfconf','0')
            from gi.repository import Gtk,Gdk
        except (ImportError,ValueError):self.skipTest('Native GTK/Xfconf bindings required')
        if not Gtk.init_check([])[0]:self.skipTest('A display is required for native CSS cascade verification')
        import runpy
        module=runpy.run_path(str(ROOT/'home/.local/bin/blacklight-wallpaper-sync.py'),run_name='dialog_style_test')
        palette={'bg_0':'#12121a','bg_1':'#191925','bg_2':'#232332','bg_3':'#303044',
                 'fg_hex':'#f1f1f7','sub_hex':'#b3b3c6','border_hex':'#45455b','accent_hex':'#c4b5fd'}
        app=Gtk.CssProvider();app.load_from_data(b'.xfsm-logout-dialog button { padding: 0; background: #ff0000; border-radius: 0; }')
        shared=Gtk.CssProvider();shared.load_from_data(module['build_native_overrides'](palette).encode())
        screen=Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen,app,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Gtk.StyleContext.add_provider_for_screen(screen,shared,Gtk.STYLE_PROVIDER_PRIORITY_USER)
        dialog=Gtk.Dialog();dialog.get_style_context().add_class('xfsm-logout-dialog');dialog.get_style_context().add_class('keycap')
        group=Gtk.Box();group.get_style_context().add_class('xfsm-logout-buttons');dialog.get_content_area().add(group)
        button=Gtk.Button(label='Example action');group.add(button)
        try:
            padding=button.get_style_context().get_padding(Gtk.StateFlags.NORMAL)
            self.assertGreaterEqual(padding.top,12)
            self.assertGreaterEqual(padding.left,14)
            button.set_sensitive(False)
            self.assertFalse(button.get_sensitive())
        finally:
            dialog.destroy()
            Gtk.StyleContext.remove_provider_for_screen(screen,shared)
            Gtk.StyleContext.remove_provider_for_screen(screen,app)

    def test_theme_reload_updates_wayland_and_x11_to_the_same_alias(self):
        try:
            import gi
            gi.require_version('Xfconf','0'); gi.require_version('GdkPixbuf','2.0')
        except (ImportError,ValueError):self.skipTest('Native desktop bindings required')
        import runpy,types
        from unittest.mock import patch
        module=runpy.run_path(str(ROOT/'home/.local/bin/blacklight-wallpaper-sync.py'),run_name='theme_refresh_test')
        calls=[]
        fake_subprocess=types.SimpleNamespace(
            check_output=lambda *a,**k:'Galinia-Live\n',
            run=lambda args,**kwargs:(calls.append(args) or types.SimpleNamespace(returncode=0,stdout='Galinia\n')))
        class NativeSettings:
            theme='Galinia'
            def get_string(self,key):return self.theme
            def set_string(self,key,value):self.theme=value;return True
        native=NativeSettings();refresh=module['reload_live_desktop']
        with patch.dict(refresh.__globals__,{'subprocess':fake_subprocess,'Gio':types.SimpleNamespace(Settings=types.SimpleNamespace(sync=lambda:None))}):
            refresh(native)
        self.assertEqual(native.theme,'Galinia-Live')
        self.assertTrue(any(command[:5]==['xfconf-query','-c','xsettings','-p','/Net/ThemeName'] and command[-1]=='Galinia-Live' for command in calls))
