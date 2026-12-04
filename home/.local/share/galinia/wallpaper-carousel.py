#!/usr/bin/python3
"""A temporary wallpaper overlay with large rounded image cards."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import math
from pathlib import Path
import re
import subprocess
import sys
import gi
gi.require_version('Gtk','3.0');gi.require_version('Gdk','3.0')
gi.require_version('GdkPixbuf','2.0');gi.require_version('Xfconf','0')
from gi.repository import Gtk,Gdk,GdkPixbuf,GLib,Xfconf
from desktop_layer import anchor_overlay
from appearance import blurred_backdrop
from PIL import Image
from wallpapers import catalogue,Selection,themed_collection,wallpaper_title

HOME=Path.home();SHARED=HOME/'.config/blacklight-rice/wallpaper'
spec=importlib.util.spec_from_file_location('galinia_gallery',Path(__file__).with_name('wallpaper-picker.py'))
gallery=importlib.util.module_from_spec(spec);spec.loader.exec_module(gallery)



def rounded(pixbuf,radius):
    image=pixbuf.add_alpha(False,0,0,0)
    width,height=image.get_width(),image.get_height();stride=image.get_rowstride()
    pixels=bytearray(image.get_pixels())
    for y in range(radius):
        for x in range(radius):
            distance=math.hypot(radius-x-.5,radius-y-.5)
            coverage=max(0,min(1,radius-distance+.5))
            if coverage>=1:continue
            for xx,yy in [(x,y),(width-1-x,y),(x,height-1-y),(width-1-x,height-1-y)]:
                offset=yy*stride+xx*4+3;pixels[offset]=int(pixels[offset]*coverage)
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(pixels)),GdkPixbuf.Colorspace.RGB,True,8,width,height,stride)


class Carousel(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.galinia.WallpaperCarousel')
        self.window=None;self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='wallpaper-cards')
        self.futures=set();self.card_futures=set();self.generation=0;self.background_generation=0;self.images=[];self.index=0;self.buttons={}

    def do_activate(self):
        if self.window:self.window.destroy();return
        Xfconf.init();self.selection=Selection(Xfconf.Channel.get('xfce4-desktop'),SHARED)
        self.window=Gtk.ApplicationWindow(application=self,title='Galinia Wallpapers')
        win=self.window;win.set_name('galinia-wallpaper-carousel');win.set_decorated(False);win.set_app_paintable(True)
        visual=win.get_screen().get_rgba_visual()
        if visual:win.set_visual(visual)
        display=Gdk.Display.get_default();monitor=display.get_primary_monitor() or display.get_monitor(0)
        rect=monitor.get_geometry();self.screen_width,self.screen_height=rect.width,rect.height
        self.cards_per_page=4 if rect.width>=1100 else (3 if rect.width>=800 else 2)
        self.card_width=max(140,min(530,int((rect.width*.90-(self.cards_per_page-1)*28)/self.cards_per_page)))
        self.card_height=int(self.card_width*.68)
        if display.__gtype__.name=='GdkWaylandDisplay':self.layer=anchor_overlay(win,monitor)
        else:
            win.set_skip_taskbar_hint(True);win.set_skip_pager_hint(True);win.set_keep_above(True);win.fullscreen()
        win.connect('key-press-event',self.key);win.connect('destroy',self.close)
        css=Gtk.CssProvider();css.load_from_data(b'''
        #galinia-wallpaper-carousel { background: #101b22; color: #eaf3f4; }
        #galinia-wallpaper-carousel label { color: #eaf3f4; }
        #galinia-wallpaper-carousel .band { background: rgba(8,25,30,.32); padding: 30px 0; }
        #galinia-wallpaper-carousel .header { letter-spacing: 2px; font-size: 11px; }
        #galinia-wallpaper-carousel button { background: rgba(12,28,34,.60); color: #ecf5f6; border: 1px solid rgba(200,235,235,.18); border-radius: 20px; padding: 8px 16px; }
        #galinia-wallpaper-carousel button:hover { background: rgba(65,95,104,.72); }
        #galinia-wallpaper-carousel .card { background: transparent; border: 2px solid transparent; border-radius: 34px; padding: 3px; box-shadow: none; }
        #galinia-wallpaper-carousel .card:hover, #galinia-wallpaper-carousel .card.selected { border-color: #b5e3df; }
        #galinia-wallpaper-carousel .caption { background: rgba(11,34,38,.70); border-radius: 0 32px 32px 0; padding: 12px; }
        #galinia-wallpaper-carousel .caption label { font-family: monospace; font-size: 11px; }
        #galinia-wallpaper-carousel .hint { color: #d4e5e6; font-size: 11px; }
        ''')
        Gtk.StyleContext.add_provider_for_screen(win.get_screen(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        overlay=Gtk.Overlay();win.add(overlay)
        self.background=Gtk.Image();self.background.set_hexpand(True);self.background.set_vexpand(True);overlay.add(self.background)
        layout=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=18);layout.set_valign(Gtk.Align.CENTER);overlay.add_overlay(layout)
        header=Gtk.Box(spacing=10,margin_start=50,margin_end=50)
        label=Gtk.Label(label='GALINIA  /  WALLPAPERS',xalign=0);label.get_style_context().add_class('header');header.pack_start(label,True,True,0)
        browse=Gtk.Button(label='Browse all');browse.connect('clicked',self.browse);header.pack_end(browse,False,False,0)
        done=Gtk.Button(label='Close  ×');done.connect('clicked',lambda *_:win.destroy());header.pack_end(done,False,False,0)
        layout.pack_start(header,False,False,0)
        band=Gtk.Box();band.get_style_context().add_class('band');layout.pack_start(band,False,False,0)
        self.row=Gtk.Box(spacing=20);self.row.set_halign(Gtk.Align.CENTER);self.row.set_valign(Gtk.Align.CENTER)
        self.row.set_size_request(-1,self.card_height+12);band.pack_start(self.row,True,True,0)
        footer=Gtk.Box(spacing=12,margin_start=50,margin_end=50)
        self.status=Gtk.Label(label='Loading image cards…',xalign=0);self.status.get_style_context().add_class('hint');footer.pack_start(self.status,True,True,0)
        self.undo=Gtk.Button(label='Undo');self.undo.set_sensitive(False);self.undo.connect('clicked',self.undo_choice);footer.pack_end(self.undo,False,False,0)
        for text,delta in [('Next →',self.cards_per_page),('← Previous',-self.cards_per_page)]:
            button=Gtk.Button(label=text);button.connect('clicked',lambda _,delta=delta:self.move(delta));footer.pack_end(button,False,False,0)
        layout.pack_start(footer,False,False,0)
        win.show_all()
        if SHARED.is_file():self.load_background(Path(SHARED.read_text().strip()))
        future=self.pool.submit(self.collection);self.track(future)
        future.add_done_callback(lambda f:GLib.idle_add(self.collection_ready,f.result() if not f.cancelled() else []))

    @staticmethod
    def collection():
        root=HOME/'.local/share/backgrounds/Blacklight-Ultra'
        active=SHARED.read_text().strip() if SHARED.is_file() else ''
        themed=themed_collection(root,active) if root.is_dir() else []
        if themed:return themed
        for root in [HOME/'Pictures/walls',HOME/'.local/share/backgrounds',Path('/usr/share/backgrounds')]:
            if root.is_dir():
                images=catalogue(root)
                if images:return images
        return []

    def collection_ready(self,images):
        if not self.window:return False
        self.images=images
        active=SHARED.read_text().strip() if SHARED.is_file() else ''
        self.index=next((i for i,p in enumerate(images) if str(p)==active),0)
        self.render();return False

    def load_background(self,path):
        self.background_generation+=1;generation=self.background_generation
        def load():
            width=min(960,self.screen_width)
            height=max(1,round(width*self.screen_height/self.screen_width))
            pixbuf=gallery.Gallery.thumbnail(path,width,height)
            source=Image.frombytes('RGB',(pixbuf.get_width(),pixbuf.get_height()),pixbuf.get_pixels(),'raw','RGB',pixbuf.get_rowstride(),1)
            blurred=blurred_backdrop(source,(self.screen_width,self.screen_height))
            return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(blurred.tobytes()),GdkPixbuf.Colorspace.RGB,False,8,self.screen_width,self.screen_height,self.screen_width*3)
        future=self.pool.submit(load);self.track(future)
        def ready(future):
            try:pixbuf=future.result()
            except Exception:return
            GLib.idle_add(self.set_background,generation,pixbuf)
        future.add_done_callback(ready)

    def set_background(self,generation,pixbuf):
        if self.window and generation==self.background_generation:self.background.set_from_pixbuf(pixbuf)
        return False

    def render(self):
        for future in tuple(self.card_futures): future.cancel()
        self.generation+=1;generation=self.generation;self.buttons={}
        for child in self.row.get_children():child.destroy()
        if not self.images:self.status.set_text('No wallpapers yet. Choose Browse all to open a folder.');return
        start=(self.index//self.cards_per_page)*self.cards_per_page;paths=self.images[start:start+self.cards_per_page];self.pending=len(paths);self.ready={}
        self.status.set_text('Loading wallpaper previews…')
        for path in paths:
            def load(path=path):return rounded(gallery.Gallery.thumbnail(path,self.card_width,self.card_height),32)
            future=self.pool.submit(load);self.track(future,card=True)
            def ready(future,path=path):
                try:pixbuf=future.result()
                except Exception:pixbuf=None
                GLib.idle_add(self.card_ready,generation,paths,path,pixbuf)
            future.add_done_callback(ready)

    def card_ready(self,generation,paths,path,pixbuf):
        if not self.window or generation!=self.generation:return False
        self.ready[path]=pixbuf;self.pending-=1
        if self.pending:return False
        for path in paths:
            pixbuf=self.ready[path]
            if pixbuf is None:continue
            button=Gtk.Button();button.get_style_context().add_class('card')
            image=Gtk.Overlay();image.add(Gtk.Image.new_from_pixbuf(pixbuf))
            caption=Gtk.Box(orientation=Gtk.Orientation.VERTICAL);caption.set_halign(Gtk.Align.END);caption.set_valign(Gtk.Align.FILL)
            caption.set_size_request(int(self.card_width*.29),-1);caption.get_style_context().add_class('caption')
            label=Gtk.Label(label=wallpaper_title(path));label.set_line_wrap(True);label.set_max_width_chars(15);label.set_justify(Gtk.Justification.CENTER)
            label.set_valign(Gtk.Align.CENTER);caption.pack_start(label,True,True,0);image.add_overlay(caption)
            button.add(image);button.set_tooltip_text(wallpaper_title(path));button.connect('clicked',lambda _,p=path:self.apply(p));self.row.pack_start(button,False,False,0)
            self.buttons[path]=button
        self.row.show_all();self.highlight();return False

    def highlight(self):
        for path,button in self.buttons.items():
            context=button.get_style_context();context.add_class('selected') if path==self.images[self.index] else context.remove_class('selected')
        self.status.set_text(f'{self.index+1} / {len(self.images)}   ·   ← → browse   ·   Click to apply   ·   Enter applies and closes   ·   Esc closes')

    def move(self,delta):
        if not self.images:return
        old=self.index//self.cards_per_page;self.index=(self.index+delta)%len(self.images)
        self.render() if self.index//self.cards_per_page!=old else self.highlight()

    def apply(self,path,close=False):
        try:
            self.selection.apply(path);self.index=self.images.index(path);self.undo.set_sensitive(True)
            if close:self.window.destroy();return
            self.load_background(path);self.highlight()
        except Exception as error:self.status.set_text(str(error))

    def undo_choice(self,*_):
        try:
            self.selection.undo();self.undo.set_sensitive(False)
            if SHARED.is_file():self.load_background(Path(SHARED.read_text().strip()))
            self.status.set_text('Previous wallpaper restored.')
        except Exception as error:self.status.set_text(str(error))

    def key(self,window,event):
        if event.keyval==Gdk.KEY_Escape:window.destroy();return True
        if event.keyval in (Gdk.KEY_Right,Gdk.KEY_Left):self.move(1 if event.keyval==Gdk.KEY_Right else -1);return True
        if event.keyval in (Gdk.KEY_Return,Gdk.KEY_KP_Enter) and self.images:self.apply(self.images[self.index],True);return True
        return False

    def browse(self,*_):
        subprocess.Popen([str(HOME/'.local/bin/galinia-wallpapers'),'--gallery'],start_new_session=True);self.window.destroy()

    def track(self,future,card=False):
        self.futures.add(future)
        if card:self.card_futures.add(future)
        def release(future):
            self.futures.discard(future);self.card_futures.discard(future)
        future.add_done_callback(release)

    def close(self,*_):
        self.window=None;self.generation+=1;self.background_generation+=1
        for future in tuple(self.futures):future.cancel()
        self.pool.shutdown(wait=False,cancel_futures=True)
        gallery.Gallery.prune_cache()


if __name__=='__main__':
    raise SystemExit(Carousel().run(sys.argv))
