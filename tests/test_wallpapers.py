"""Catalogue and desktop mutation tests run without a display or live settings."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('wallpapers', ROOT/'home/.local/share/galinia/wallpapers.py')
wallpapers = importlib.util.module_from_spec(spec); spec.loader.exec_module(wallpapers)


class Channel:
    def __init__(self):
        self.props = {'/backdrop/screen0/monitorA/workspace0/last-image': '/original.jpg',
                      '/backdrop/screen0/monitorA/workspace0/backdrop-cycle-enable': True}
        self.fail = False
    def get_properties(self, _): return dict(self.props)
    def set_bool(self, key, value): self.props[key] = value; return True
    def set_string(self, key, value):
        if self.fail:
            self.fail = False; return False
        self.props[key] = value; return True


class Wallpapers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.shared = self.root/'state/wallpaper'
        self.channel = Channel(); self.model = wallpapers.Selection(self.channel, self.shared)
        self.image = self.root/'new wallpaper.png'; self.image.write_bytes(b'fixture')

    def test_catalogue_filters_hidden_directories_and_has_a_limit(self):
        hidden = self.root/'.private'; hidden.mkdir(); (hidden/'hidden.jpg').touch()
        (self.root/'not-an-image.txt').touch()
        (self.root/'other.JPEG').touch()
        found = wallpapers.catalogue(self.root)
        self.assertEqual(set(found), {self.image, self.root/'other.JPEG'})
        self.assertEqual(len(wallpapers.catalogue(self.root, limit=1)), 1)

    def test_apply_and_undo_restore_wallpaper_and_slideshow(self):
        wallpapers.atomic_write(self.shared, '/original.jpg\n')
        before = dict(self.channel.props)
        self.model.apply(self.image)
        self.assertEqual(self.shared.read_text().strip(), str(self.image))
        self.assertFalse(self.channel.props['/backdrop/screen0/monitorA/workspace0/backdrop-cycle-enable'])
        self.model.undo()
        self.assertEqual(self.channel.props, before)
        self.assertEqual(self.shared.read_text(), '/original.jpg\n')

    def test_failed_apply_rolls_back_shared_file_and_desktop(self):
        wallpapers.atomic_write(self.shared, '/original.jpg\n')
        before = dict(self.channel.props); self.channel.fail = True
        with self.assertRaises(RuntimeError): self.model.apply(self.image)
        self.assertEqual(self.channel.props, before)
        self.assertEqual(self.shared.read_text(), '/original.jpg\n')

    def test_multiple_selections_undo_to_original_not_last_click(self):
        before = dict(self.channel.props)
        self.model.apply(self.image)
        other = self.root/'other.png'; other.touch(); self.model.apply(other)
        self.model.undo(); self.assertEqual(self.channel.props, before)
        self.assertFalse(self.shared.exists())

    def test_carousel_groups_theme_variants_and_keeps_the_active_image(self):
        first = self.root/'wallz_Graphite Mono_1. First.png'; first.touch()
        active = self.root/'wallz_Graphite Mono_2. Second.png'; active.touch()
        other = self.root/'wallz_Material Sakura_3. Third.png'; other.touch()
        selected = wallpapers.themed_collection(self.root, str(active))
        self.assertEqual(selected, [active, other])
        self.assertEqual(wallpapers.wallpaper_title(active), 'Graphite Mono')

    def test_missing_targets_do_not_change_shared_state(self):
        self.channel.props.clear()
        with self.assertRaises(RuntimeError): self.model.apply(self.image)
        self.assertFalse(self.shared.exists())

    def test_thumbnail_identity_changes_when_file_changes(self):
        before = wallpapers.thumbnail_key(self.image)
        self.image.write_bytes(b'changed wallpaper fixture')
        self.assertNotEqual(wallpapers.thumbnail_key(self.image), before)


class AlphaThumbnails(unittest.TestCase):
    def test_rgba_wallpaper_is_cached_as_rgb_and_can_be_reopened(self):
        try:
            import gi
            gi.require_version('Gtk','3.0'); gi.require_version('GdkPixbuf','2.0'); gi.require_version('Xfconf','0')
            from gi.repository import GdkPixbuf
        except (ImportError, ValueError):
            self.skipTest('Native GTK/GdkPixbuf/Xfconf bindings required')
        import sys
        sys.path.insert(0, str(ROOT/'home/.local/share/galinia'))
        spec = importlib.util.spec_from_file_location('wallpaper_thumbnail_test', ROOT/'home/.local/share/galinia/wallpaper-picker.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            module.CACHE = Path(tmp)/'cache'; image = Path(tmp)/'alpha.png'
            rgba = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 16, 16)
            rgba.fill(0xff804080); rgba.savev(str(image), 'png', [], [])
            thumbnail = module.Gallery.thumbnail(image)
            self.assertFalse(thumbnail.get_has_alpha())
            self.assertEqual((thumbnail.get_width(), thumbnail.get_height()), (205,124))
            self.assertEqual(len(list(module.CACHE.glob('*.jpg'))), 1)
            self.assertEqual(module.Gallery.thumbnail(image).get_width(), 205)

    def test_carousel_card_corners_are_transparent_and_center_is_opaque(self):
        try:
            import gi
            gi.require_version('Gtk','3.0'); gi.require_version('GdkPixbuf','2.0'); gi.require_version('Xfconf','0')
            from gi.repository import GdkPixbuf
        except (ImportError, ValueError):
            self.skipTest('Native GTK/GdkPixbuf/Xfconf bindings required')
        import sys
        sys.path.insert(0, str(ROOT/'home/.local/share/galinia'))
        spec = importlib.util.spec_from_file_location('wallpaper_carousel_test', ROOT/'home/.local/share/galinia/wallpaper-carousel.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 100, 60); image.fill(0xffffffff)
        card = module.rounded(image, 16); pixels = card.get_pixels()
        self.assertEqual(pixels[3], 0)
        self.assertEqual(pixels[30*card.get_rowstride()+50*4+3], 255)
