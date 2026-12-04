#!/usr/bin/python3
"""A bounded, on-demand wallpaper gallery for Galinia."""
from concurrent.futures import ThreadPoolExecutor
import os
import math
import tempfile
from pathlib import Path
import sys
import gi
gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0')
gi.require_version('GdkPixbuf', '2.0'); gi.require_version('Xfconf', '0')
from gi.repository import Gtk, Gdk, GdkPixbuf, Gio, GLib, Xfconf
from wallpapers import catalogue, Selection, thumbnail_key

HOME = Path.home()
SHARED = HOME / '.config/blacklight-rice/wallpaper'
PAGE_SIZE = 24
CACHE = Path(os.environ.get("XDG_CACHE_HOME", str(HOME / ".cache"))) / "galinia/wallpapers"


class Gallery(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.galinia.Wallpapers')
        self.window = None
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='wallpaper')
        self.generation = 0
        self.catalogue_generation = 0
        self.catalogue_future = None
        self.futures = []
        self.images = []
        self.filtered = []
        self.offset = 0
        self.search_timer = 0
        self.tiles = {}

    def do_activate(self):
        if self.window:
            self.window.present(); return
        Xfconf.init()
        self.selection = Selection(Xfconf.Channel.get('xfce4-desktop'), SHARED)
        self.window = Gtk.ApplicationWindow(application=self, title='Galinia · Wallpapers')
        self.window.set_default_size(1000, 720)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.set_name('galinia-wallpapers')
        self.window.connect('key-press-event', self.key)
        self.window.connect('destroy', self.close)
        css = Gtk.CssProvider()
        css.load_from_data(b'''
        #galinia-wallpapers { background: #141821; color: #f2f4f8; }
        #galinia-wallpapers label { color: #e0e5ed; }
        #galinia-wallpapers .heading { font-size: 26px; font-weight: bold; color: #efb579; }
        #galinia-wallpapers .muted { color: #b7c0ce; }
        #galinia-wallpapers button { background: #232c3b; color: #edf1f7; border: 1px solid #3b4a61; border-radius: 9px; padding: 7px 12px; }
        #galinia-wallpapers button:hover { background: #324158; }
        #galinia-wallpapers button.suggested-action { background: #efb579; color: #141821; border-color: #efb579; }
        #galinia-wallpapers button:focus { outline: 2px solid #efb579; outline-offset: 1px; }
        #galinia-wallpapers .wallpaper { background: #1d2532; padding: 6px; }
        #galinia-wallpapers .wallpaper.current { border: 2px solid #efb579; padding: 5px; }
        #galinia-wallpapers entry { background: #1b2433; color: #edf1f7; border-radius: 8px; }
        #galinia-wallpapers flowboxchild { padding: 4px; }
        #galinia-wallpapers scrolledwindow { border: none; }
        ''')
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=22); self.window.add(root)
        title = Gtk.Label(label='Find your next wallpaper.', xalign=0); title.get_style_context().add_class('heading'); root.pack_start(title, False, False, 0)
        hint = Gtk.Label(label='Click a wallpaper to apply it instantly. Your desktop colors follow automatically.', xalign=0)
        hint.get_style_context().add_class('muted'); root.pack_start(hint, False, False, 0)
        toolbar = Gtk.Box(spacing=10); root.pack_start(toolbar, False, False, 0)
        self.folders = Gtk.ComboBoxText()
        roots = [HOME/'Pictures/walls', HOME/'Pictures/Wallpapers', HOME/'.local/share/backgrounds', Path('/usr/share/backgrounds')]
        if SHARED.is_file():
            active = Path(SHARED.read_text().strip()).parent
            if active.is_dir() and not any(active.is_relative_to(folder) for folder in roots): roots.insert(0, active)
        self.roots = [folder for folder in roots if folder.is_dir()]
        for folder in self.roots: self.folders.append(str(folder), folder.name[:28])
        toolbar.pack_start(self.folders, False, False, 0)
        choose = Gtk.Button(label='Choose folder…'); choose.connect('clicked', self.choose_folder); toolbar.pack_start(choose, False, False, 0)
        self.search = Gtk.SearchEntry(placeholder_text='Search wallpapers'); self.search.connect('search-changed', self.search_changed)
        toolbar.pack_end(self.search, True, True, 0)
        self.spinner = Gtk.Spinner(); toolbar.pack_start(self.spinner, False, False, 0)
        scroll = Gtk.ScrolledWindow(); scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC); root.pack_start(scroll, True, True, 0)
        self.scroll = scroll
        self.grid = Gtk.FlowBox(); self.grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self.grid.set_min_children_per_line(3); self.grid.set_max_children_per_line(4); self.grid.set_homogeneous(True)
        self.grid.set_valign(Gtk.Align.START); scroll.add(self.grid)
        footer = Gtk.Box(spacing=10); root.pack_end(footer, False, False, 0)
        self.status = Gtk.Label(label='Loading wallpapers…', xalign=0); self.status.set_line_wrap(True); footer.pack_start(self.status, True, True, 0)
        self.previous = Gtk.Button(label='Previous'); self.previous.connect('clicked', lambda *_: self.change_page(-PAGE_SIZE))
        self.next = Gtk.Button(label='Next'); self.next.connect('clicked', lambda *_: self.change_page(PAGE_SIZE))
        self.undo = Gtk.Button(label='Undo'); self.undo.set_sensitive(False); self.undo.connect('clicked', self.undo_choice)
        done = Gtk.Button(label='Done'); done.connect('clicked', lambda *_: self.window.destroy()); done.get_style_context().add_class('suggested-action')
        for widget in (done, self.next, self.previous, self.undo): footer.pack_end(widget, False, False, 0)
        self.folders.connect('changed', self.load_folder)
        self.window.show_all()
        if self.roots: self.folders.set_active(0)
        else: self.status.set_text('Choose a folder to start.')

    def key(self, window, event):
        if event.keyval == Gdk.KEY_Escape:
            window.destroy(); return True
        return False

    def close(self, *_):
        self.generation += 1
        self.catalogue_generation += 1
        if self.catalogue_future: self.catalogue_future.cancel()
        if self.search_timer: GLib.source_remove(self.search_timer)
        for future in self.futures: future.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.window = None
        self.prune_cache()

    @staticmethod
    def prune_cache():
        # Keep a small cache; existing previews can always be regenerated.
        try:
            entries = sorted(CACHE.glob('*.jpg'), key=lambda p: p.stat().st_mtime, reverse=True)
            for path in entries[512:]: path.unlink(missing_ok=True)
        except OSError: pass

    def load_folder(self, *_):
        folder = self.folders.get_active_id()
        if not folder: return
        self.generation += 1
        self.images = []; self.filtered = []
        for child in self.grid.get_children(): child.destroy()
        self.previous.set_sensitive(False); self.next.set_sensitive(False)
        self.catalogue_generation += 1; generation = self.catalogue_generation
        if self.catalogue_future: self.catalogue_future.cancel()
        for future in self.futures: future.cancel()
        self.futures.clear()
        self.status.set_text('Finding wallpapers…'); self.spinner.start()
        future = self.pool.submit(catalogue, Path(folder))
        self.catalogue_future = future
        def finished(future):
            try: images = future.result()
            except Exception: images = []
            GLib.idle_add(self.catalogue_ready, generation, images)
        future.add_done_callback(finished)

    def catalogue_ready(self, generation, images):
        if not self.window or generation != self.catalogue_generation: return False
        self.images = images; self.filter_images(); return False

    def search_changed(self, *_):
        if self.search_timer: GLib.source_remove(self.search_timer)
        self.search_timer = GLib.timeout_add(180, self.filter_images)

    def filter_images(self):
        self.search_timer = 0
        query = self.search.get_text().casefold()
        self.filtered = [p for p in self.images if query in p.stem.casefold()]
        self.offset = 0; self.render(); return False

    def change_page(self, delta):
        self.offset = max(0, self.offset + delta); self.render()

    @staticmethod
    def thumbnail(path, target_width=205, target_height=124):
        CACHE.mkdir(parents=True, exist_ok=True)
        cached = CACHE / (thumbnail_key(path, target_width, target_height) + '.jpg')
        if cached.is_file():
            try:
                return GdkPixbuf.Pixbuf.new_from_file(str(cached))
            except GLib.Error:
                cached.unlink(missing_ok=True)
        info = GdkPixbuf.Pixbuf.get_file_info(str(path))
        if info[0] is None or info[1]*info[2] > 60000000:
            raise ValueError('Image is unsupported or too large to preview.')
        scale = max(target_width/info[1], target_height/info[2])
        width, height = math.ceil(info[1]*scale), math.ceil(info[2]*scale)
        if max(width, height) > 4096:
            raise ValueError('Image aspect ratio is too extreme for a wallpaper preview.')
        image = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), width, height, False)
        pixbuf = image.new_subpixbuf(max(0,(image.get_width()-target_width)//2), max(0,(image.get_height()-target_height)//2),target_width,target_height)
        # PNG wallpapers may carry alpha. JPEG encoders require RGB, so
        # composite explicitly rather than dropping a valid image on save.
        if pixbuf.get_has_alpha():
            rgb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, target_width, target_height)
            rgb.fill(0x141821ff)
            pixbuf.composite(rgb, 0, 0, target_width, target_height, 0, 0, 1, 1, GdkPixbuf.InterpType.BILINEAR, 255)
            pixbuf = rgb
        fd, temporary = tempfile.mkstemp(prefix='.thumbnail-', dir=CACHE)
        os.close(fd)
        try:
            pixbuf.savev(temporary, 'jpeg', ['quality'], ['85'])
            os.replace(temporary, cached)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return pixbuf

    def render(self):
        self.generation += 1; generation = self.generation
        for future in self.futures: future.cancel()
        self.futures.clear(); self.tiles.clear()
        for child in self.grid.get_children(): child.destroy()
        self.page_images = self.filtered[self.offset:self.offset+PAGE_SIZE]
        self.ready_images = {}; self.pending = len(self.page_images)
        self.previous.set_sensitive(self.offset > 0)
        self.next.set_sensitive(self.offset+PAGE_SIZE < len(self.filtered))
        if not self.pending:
            self.spinner.stop(); self.status.set_text('No matching images. Try another search or folder.'); return
        self.spinner.start(); self.status.set_text('Loading image previews…')
        for path in self.page_images:
            future = self.pool.submit(self.thumbnail, path); self.futures.append(future)
            def finished(future, path=path, generation=generation):
                try: pixbuf = future.result()
                except Exception: pixbuf = None
                GLib.idle_add(self.preview_ready, generation, path, pixbuf)
            future.add_done_callback(finished)

    def preview_ready(self, generation, path, pixbuf):
        if not self.window or generation != self.generation: return False
        self.ready_images[path] = pixbuf; self.pending -= 1
        self.status.set_text(f'Loading image previews · {len(self.page_images)-self.pending}/{len(self.page_images)}')
        if self.pending: return False
        for path in self.page_images:
            pixbuf = self.ready_images[path]
            if pixbuf is None: continue
            button = Gtk.Button(); button.get_style_context().add_class('wallpaper')
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
            image = Gtk.Image.new_from_pixbuf(pixbuf)
            label = Gtk.Label(label=path.stem.replace('_', ' ')); label.set_max_width_chars(23); label.set_ellipsize(3)
            box.pack_start(image, False, False, 0); box.pack_start(label, False, False, 0)
            button.add(box); button.set_tooltip_text(str(path)); button.connect('clicked', lambda _, p=path: self.apply(p))
            self.grid.add(button); self.tiles[path] = button
        self.highlight_current()
        self.spinner.stop(); self.grid.show_all(); self.scroll.get_vadjustment().set_value(0)
        count = len(self.filtered); missing = len(self.page_images)-len(self.tiles)
        self.status.set_text(f'{count} wallpapers · {self.offset+1}–{min(count,self.offset+PAGE_SIZE)}' +
                             (f' · {missing} previews unavailable' if missing else '') + ' · Click to apply')
        return False

    def highlight_current(self):
        current = SHARED.read_text().strip() if SHARED.is_file() else ''
        for path, button in self.tiles.items():
            context = button.get_style_context()
            context.add_class('current') if str(path.resolve()) == current else context.remove_class('current')

    def apply(self, path):
        try:
            selected = self.selection.apply(path); self.undo.set_sensitive(True); self.highlight_current()
            self.status.set_text('Applied ' + selected.stem + ' · Undo returns to your previous wallpaper.')
        except Exception as error: self.status.set_text(str(error))

    def undo_choice(self, *_):
        try:
            self.selection.undo(); self.undo.set_sensitive(False); self.highlight_current(); self.status.set_text('Previous wallpaper restored.')
        except Exception as error: self.status.set_text(str(error))

    def choose_folder(self, *_):
        dialog = Gtk.FileChooserDialog(title='Choose a wallpaper folder', transient_for=self.window, action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Open', Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            folder = Path(dialog.get_filename())
            if folder not in self.roots:
                self.roots.append(folder); self.folders.append(str(folder), folder.name[:28])
            self.folders.set_active_id(str(folder))
        dialog.destroy()


if __name__ == '__main__':
    raise SystemExit(Gallery().run(sys.argv))
