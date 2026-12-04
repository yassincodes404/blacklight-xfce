#!/usr/bin/env python3
"""
Blacklight Wallpaper-Adaptive System Rice Engine
Maintains a clean, deep obsidian base (#0a0a0d / #101015) that blends seamlessly
with the #000000 terminal, while adapting accent highlights, taskbar icons,
desktop widget to the active wallpaper.
"""

import colorsys
import tempfile
import json
import os
import subprocess
import sys
from pathlib import Path

import gi
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Xfconf", "0")
from gi.repository import GdkPixbuf, Gio, GLib, Xfconf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'share/galinia'))
import preferences
from notifications import theme_css

HOME = Path.home()
PALETTE_DIR = HOME / ".config/blacklight-rice"
PALETTE_JSON = PALETTE_DIR / "palette.json"
GTK3_THEME_DIR = HOME / ".local/share/themes/Blacklight-Ultra/gtk-3.0"
GTK4_THEME_DIR = HOME / ".local/share/themes/Blacklight-Ultra/gtk-4.0"
XFWM4_DIR = HOME / ".local/share/themes/Blacklight-Ultra-Rounded/xfwm4"
USER_GTK3_CSS = HOME / ".config/gtk-3.0/gtk.css"
USER_GTK4_CSS = HOME / ".config/gtk-4.0/gtk.css"

def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def clamp(v, lo=0, hi=255):
    return max(lo, min(hi, int(round(v))))


def rgb_to_hex(rgb):
    return f"#{clamp(rgb[0]):02x}{clamp(rgb[1]):02x}{clamp(rgb[2]):02x}"


def hls_to_rgb255(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return [clamp(r * 255), clamp(g * 255), clamp(b * 255)]


SHARED_WALLPAPER = PALETTE_DIR / "wallpaper"
DEFAULT_WALLPAPER = HOME / ".local/share/backgrounds/Galinia/galinia-dusk.png"


def get_active_wallpaper() -> Path:
    if SHARED_WALLPAPER.is_file():
        selected = Path(SHARED_WALLPAPER.read_text().strip())
        if selected.is_file():
            return selected
    return DEFAULT_WALLPAPER


def share_wallpaper(channel, wallpaper, mirrored):
    properties = channel.get_properties("/backdrop")
    targets = {prop for prop in properties if prop.endswith("/last-image")}

    if os.environ.get("XDG_SESSION_TYPE") != "wayland":
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        if Gdk.init_check([])[0]:
            screen = Gdk.Screen.get_default()
            workspace = channel.get_int("/backdrop/single-workspace-number", 0)
            for index in range(screen.get_n_monitors()):
                connector = screen.get_monitor_plug_name(index)
                if connector:
                    prefix = f"/backdrop/screen0/monitor{connector}/workspace{workspace}"
                    if not channel.has_property(f"{prefix}/image-style"):
                        channel.set_int(f"{prefix}/image-style", 5)
                    targets.add(f"{prefix}/last-image")

    if os.environ.get("XDG_SESSION_TYPE") == "wayland":
        # XFCE 4.20 settings can write the display model while the desktop
        # reads the compositor connector (for example HDMI-A-1).
        workspace = channel.get_int("/backdrop/single-workspace-number", 0)
        for status in Path("/sys/class/drm").glob("card*-*/status"):
            if status.read_text().strip() != "connected":
                continue
            connector = status.parent.name.split("-", 1)[1]
            prefix = f"/backdrop/screen0/monitor{connector}/workspace{workspace}"
            style = f"{prefix}/image-style"
            if not channel.has_property(style):
                channel.set_int(style, 5)  # Zoomed.
            targets.add(f"{prefix}/last-image")

    for prop in sorted(targets):
        if properties.get(prop) != str(wallpaper):
            mirrored[prop] = str(wallpaper)
            if not channel.set_string(prop, str(wallpaper)):
                mirrored.pop(prop, None)


def extract_palette_from_wallpaper(img_path: Path) -> dict:
    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(img_path), 96, 96, False)
        pixels = pixbuf.get_pixels()
        w = pixbuf.get_width()
        h = pixbuf.get_height()
        rowstride = pixbuf.get_rowstride()
        n_chan = pixbuf.get_n_channels()

        rgb_list = []
        vivid_samples = []
        for y in range(h):
            row_off = y * rowstride
            for x in range(w):
                idx = row_off + x * n_chan
                r = pixels[idx]
                g = pixels[idx + 1]
                b = pixels[idx + 2]
                lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
                hue, light, sat = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
                rgb_list.append((lum, r, g, b, hue, light, sat))
                if sat > 0.28 and 0.16 < light < 0.88:
                    weight = (sat ** 1.3) * (0.4 + 0.6 * min(1.0, light * 1.4))
                    vivid_samples.append((weight, hue, light, sat, r, g, b))
    except Exception:
        rgb_list = []
        vivid_samples = []

    if not rgb_list:
        rgb_list = [(20.0, 14, 14, 18, 0.66, 0.06, 0.04)]

    n = len(rgb_list)
    # Only treat wallpaper as colored if >= 4.5% of the image has distinct color
    # (prevents tiny floor notes or compression artifacts on black wallpapers from turning windows brown/yellow)
    has_color = len(vivid_samples) >= int(n * 0.045)
    # The supplied wallpaper concentrates its color in the small flame mark.
    branded = img_path == DEFAULT_WALLPAPER or img_path == DEFAULT_WALLPAPER.with_suffix(".svg")
    has_color = has_color or branded
    is_mono = not has_color

    if branded:
        dom_hue, dom_sat = 0.075, 0.75
    elif has_color:
        bins = [0.0] * 24
        hue_sum = [0.0] * 24
        sat_sum = [0.0] * 24
        for w_val, hue, light, sat, r, g, b in vivid_samples:
            b_idx = int(hue * 24) % 24
            bins[b_idx] += w_val
            hue_sum[b_idx] += hue * w_val
            sat_sum[b_idx] += sat * w_val
        best_bin = max(range(24), key=lambda i: bins[i])
        dom_hue = (hue_sum[best_bin] / bins[best_bin]) % 1.0
        dom_sat = min(0.75, max(0.35, sat_sum[best_bin] / bins[best_bin]))
    else:
        dom_hue = 0.66
        dom_sat = 0.05

    # Keep surfaces ultra-clean deep obsidian (#0a0a0d -> #101015 -> #18181f) with at most 5% hue whisper
    # so window frames and internal windows NEVER look muddy brown/yellow and always match the #000000 terminal!
    surf_s = 0.06 if has_color else 0.05
    bg_0 = hls_to_rgb255(dom_hue, 0.060, surf_s)  # ~#0a0a0c
    bg_1 = hls_to_rgb255(dom_hue, 0.088, surf_s)  # ~#111113
    bg_2 = hls_to_rgb255(dom_hue, 0.122, surf_s)  # ~#19191c
    bg_3 = hls_to_rgb255(dom_hue, 0.175, surf_s * 1.2)  # ~#242429
    border = hls_to_rgb255(dom_hue, 0.225, surf_s * 1.1)  # ~#2b2b31 (clean subtle dark graphite border)

    if is_mono:
        accent = [205, 198, 242]       # #f2f2f8 crisp ice white
        accent_soft = [167, 161, 202]  # #b4b4c2 clean silver
        fg_0 = [240, 240, 246]         # #f0f0f6
        fg_1 = [166, 166, 180]         # #a6a6b4
    else:
        accent = hls_to_rgb255(dom_hue, 0.80, min(0.70, max(0.42, dom_sat * 0.95)))
        accent_soft = hls_to_rgb255(dom_hue, 0.64, min(0.45, max(0.25, dom_sat * 0.65)))
        fg_0 = [240, 240, 245]
        fg_1 = [170, 170, 182]

    sel_fg = bg_0

    return {
        "wallpaper": str(img_path),
        "is_mono": is_mono,
        "bg_0_rgb": bg_0,
        "bg_1_rgb": bg_1,
        "bg_2_rgb": bg_2,
        "bg_3_rgb": bg_3,
        "border_rgb": border,
        "accent_rgb": accent,
        "accent_soft_rgb": accent_soft,
        "bg_0": rgb_to_hex(bg_0),
        "bg_1": rgb_to_hex(bg_1),
        "bg_2": rgb_to_hex(bg_2),
        "bg_3": rgb_to_hex(bg_3),
        "border_hex": rgb_to_hex(border),
        "accent_hex": rgb_to_hex(accent),
        "accent_soft_hex": rgb_to_hex(accent_soft),
        "fg_hex": rgb_to_hex(fg_0),
        "sub_hex": rgb_to_hex(fg_1),
        "sel_fg_hex": rgb_to_hex(sel_fg),
        "bg_rgb": bg_0,
        "card_rgb": bg_1,
    }


def build_custom_gtk3_css(pal: dict) -> str:
    b0r, b0g, b0b = pal["bg_0_rgb"]
    b1r, b1g, b1b = pal["bg_1_rgb"]
    b2r, b2g, b2b = pal["bg_2_rgb"]
    b3r, b3g, b3b = pal["bg_3_rgb"]
    ar, ag, ab = pal["accent_rgb"]

    return f"""/* ==========================================================================
   Blacklight Wallpaper-Adaptive System Rice (GTK 3.0)
   Auto-generated by blacklight-wallpaper-sync.py
   ========================================================================== */

@define-color theme_fg_color {pal['fg_hex']};
@define-color theme_text_color {pal['fg_hex']};
@define-color theme_bg_color {pal['bg_0']};
@define-color theme_base_color {pal['bg_1']};
@define-color theme_selected_bg_color {pal['bg_3']};
@define-color theme_selected_fg_color {pal['accent_hex']};
@define-color borders {pal['border_hex']};
@define-color galinia_surface_alt {pal['bg_2']};
@define-color galinia_muted {pal['sub_hex']};

/* --- Global High-Visibility Text Cursor (Caret) & Selection --- */
*,
entry,
spinbutton,
textview,
textview text,
view {{
    caret-color: #ffffff;
    -gtk-secondary-caret-color: {pal['accent_hex']};
}}

selection,
*:selected {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
}}

/* --- Transparent main bar; keep foreground widgets fully opaque --- */
.xfce4-panel.background {{
    padding: 0 6px;
    background-image: none;
    background-color: transparent;
    border: none;
    border-bottom: none;
    border-radius: 0;
    box-shadow: none;
    color: {pal['fg_hex']};
    font-family: "Noto Sans", sans-serif;
    font-size: 11px;
    font-weight: 500;
}}

.xfce4-panel.background button,
.xfce4-panel.background button.flat {{
    min-height: 0;
    min-width: 0;
    background-image: none;
    background-color: rgba(16, 16, 25, 0.88);
    border: 1px solid alpha({pal['accent_hex']}, 0.18);
    border-image: none;
    border-radius: 14px;
    box-shadow: none;
    color: {pal['accent_hex']};
    margin: 3px 2px;
    padding: 0 5px;
}}

.xfce4-panel.background image,
.xfce4-panel.background button image {{
    padding: 0;
    margin: 0;
    min-width: 0;
    min-height: 0;
    color: {pal['accent_hex']};
    -gtk-icon-shadow: none;
}}

/* Keep every panel control clear when hovered, pressed or toggled. */
.xfce4-panel.background button:hover,
.xfce4-panel.background button:active,
.xfce4-panel.background button:checked,
.xfce4-panel.background button:focus {{
    background-image: none;
    background-color: rgba(16, 16, 25, 0.88);
    border: 1px solid alpha({pal['accent_hex']}, 0.18);
    outline-style: none;
    box-shadow: none;
}}
.xfce4-panel.background button:checked,
.xfce4-panel.background button:focus {{
    box-shadow: inset 0 -2px 0 {pal['accent_hex']};
}}

/* Consistent task-button hit areas around 16px icons. */
.xfce4-panel.background .tasklist button {{
    background-color: transparent;
    border-color: transparent;
    min-width: 28px;
    min-height: 0;
    margin: 3px 2px;
    padding: 0;
}}
#clock-button {{
    padding: 0 9px;
    margin: 3px 2px;
    font-weight: 500;
    color: {pal['fg_hex']};
}}

/* Plugin containers must not paint opaque rectangles over the transparent bar. */
#XfcePanelWindowWrapper,
#XfcePanelWindowWrapper.xfce4-panel,
.xfce4-panel .systray,
.xfce4-panel > box {{
    background-image: none;
    background-color: transparent;
    color: {pal['accent_hex']};
    border: none;
    border-radius: 0;
    box-shadow: none;
}}

/* Stable pill surfaces belong to plugin groups, never hover rectangles. */
.xfce4-panel #tasklist-3,
.xfce4-panel #clock-9,
.xfce4-panel #systray-5,
.xfce4-panel #notification-plugin-6,
.xfce4-panel #power-manager-plugin-7,
.xfce4-panel #pulseaudio-8 {{
    background-image: none;
    background-color: rgba(16, 16, 25, 0.88);
    color: {pal['fg_hex']};
    border: 1px solid alpha({pal['accent_hex']}, 0.18);
    border-radius: 15px;
    margin: 4px 3px;
    padding: 0 6px;
}}
.xfce4-panel #systray-5 {{ border-radius: 15px 0 0 15px; margin-right: 0; border-right: none; }}
.xfce4-panel #notification-plugin-6,
.xfce4-panel #power-manager-plugin-7 {{ border-radius: 0; margin-left: 0; margin-right: 0; border-left: none; border-right: none; }}
.xfce4-panel #pulseaudio-8 {{ border-radius: 0 15px 15px 0; margin-left: 0; border-left: none; }}
.xfce4-panel #clock-9 {{ padding: 0 10px; }}

/* Quiet, rounded scrollbars shared across native apps. */
scrollbar {{ background-color: transparent; }}
scrollbar slider {{ background-color: {pal['border_hex']}; border-radius: 8px; min-width: 6px; min-height: 6px; }}
scrollbar slider:hover {{ background-color: {pal['sub_hex']}; }}

/* Native XFCE clock calendar: GTK3 draws days through calendar states. */
calendar, calendar.view {{
    background-image: none;
    background-color: {pal['bg_1']};
    color: {pal['fg_hex']};
    border: 1px solid {pal['border_hex']};
    border-radius: 14px;
    padding: 16px;
    min-width: 280px;
    min-height: 230px;
    font-family: "Noto Sans", sans-serif;
    font-size: 13px;
    -GtkCalendar-horizontal-separation: 10;
    -GtkCalendar-vertical-separation: 8;
}}
calendar.header {{
    background-color: {pal['bg_2']};
    color: {pal['fg_hex']};
    border: none;
    border-bottom: 1px solid {pal['border_hex']};
    border-radius: 10px;
    font-weight: bold;
}}
calendar.button {{ background-image: none; background-color: transparent; color: {pal['accent_hex']}; border: none; box-shadow: none; }}
calendar.button:hover {{ background-color: {pal['bg_3']}; color: {pal['fg_hex']}; border-radius: 8px; }}
calendar.highlight {{ color: {pal['sub_hex']}; font-weight: bold; }}
calendar:selected {{ background-color: {pal['accent_hex']}; color: {pal['bg_0']}; border-radius: 7px; }}
calendar:indeterminate {{ color: alpha({pal['fg_hex']}, 0.35); }}
calendar:backdrop {{ color: {pal['fg_hex']}; border-color: {pal['border_hex']}; }}

/* Shared window surfaces, including legacy Xfce notebook pages and dialogs. */
window.background, dialog.background, messagedialog.background,
window.background:backdrop, dialog.background:backdrop,
notebook, notebook > stack, notebook > stack:backdrop,
notebook > stack > box, notebook > stack > grid,
.dialog-vbox, .dialog-action-area {{
    background-image: none;
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}

#galinia-settings-search {{
    min-height: 34px;
    border-radius: 11px;
}}

/* --- 2. Entries, Search & Application Finder --- */
entry,
searchentry,
#whiskermenu-window entry {{
    min-height: 30px;
    padding: 2px 10px;
    border-radius: 8px;
    background-color: {pal['bg_2']};
    color: {pal['fg_hex']};
    caret-color: #ffffff;
    border: 1px solid {pal['border_hex']};
    box-shadow: none;
    border-image: none;
}}

entry:focus,
searchentry:focus,
#whiskermenu-window entry:focus {{
    border-color: {pal['accent_hex']};
    background-color: {pal['bg_2']};
    box-shadow: none;
    border-image: none;
}}

entry image,
searchentry image {{
    color: {pal['sub_hex']};
}}

/* --- 3. Internal Windows, Settings Manager, Thunar & Dialogs --- */
window.background,
dialog.background,
messagedialog.background,
.xfce4-settings-manager {{
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}

headerbar,
.titlebar,
toolbar,
.primary-toolbar {{
    background-color: {pal['bg_0']};
    background-image: none;
    color: {pal['fg_hex']};
    border-bottom: 1px solid {pal['border_hex']};
    box-shadow: none;
}}

toolbar button,
.primary-toolbar button,
.path-bar button {{
    color: {pal['fg_hex']};
    border-radius: 7px;
}}

toolbar button:hover,
.primary-toolbar button:hover,
.path-bar button:hover {{
    background-color: {pal['bg_2']};
    color: {pal['accent_hex']};
}}

iconview.view,
.view {{
    background-color: transparent;
    color: {pal['fg_hex']};
    border-radius: 8px;
}}

iconview.view cell:hover {{
    background-color: {pal['bg_2']};
    color: #ffffff;
}}

iconview.view:selected,
treeview.view:selected,
row:selected {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
    border-radius: 7px;
}}

/* Thunar Sidebar & Places Sidebar */
.sidebar,
.sidebar .view,
placessidebar,
placessidebar list,
.thunar .sidebar,
.thunar treeview.view {{
    background-color: {pal['bg_1']};
    color: {pal['fg_hex']};
    border-right: 1px solid {pal['border_hex']};
}}

placessidebar row,
.sidebar row {{
    border-radius: 7px;
    margin: 2px 5px;
    padding: 4px 6px;
}}

placessidebar row:hover,
.sidebar row:hover {{
    background-color: {pal['bg_2']};
}}

placessidebar row:selected,
.sidebar row:selected,
.thunar .sidebar treeview.view:selected {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
}}

.thunar scrolledwindow,
.thunar .standard-view,
exo-icon-view.view {{
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}

statusbar {{
    background-color: {pal['bg_1']};
    color: {pal['sub_hex']};
    border-top: 1px solid {pal['border_hex']};
}}

/* Shared app controls; panel interaction styling is isolated above. */
window:not(.xfce4-panel) button:not(.flat):not(.titlebutton),
dialog button:not(.flat):not(.titlebutton),
messagedialog button:not(.flat):not(.titlebutton) {{
    background-color: {pal['bg_2']};
    color: {pal['fg_hex']};
    border: 1px solid {pal['border_hex']};
    border-radius: 10px;
    padding: 5px 12px;
    box-shadow: none;
    background-image: none;
}}
window:not(.xfce4-panel) button:not(.flat):not(.titlebutton):hover,
dialog button:not(.flat):not(.titlebutton):hover,
messagedialog button:not(.flat):not(.titlebutton):hover {{
    background-color: {pal['bg_3']};
    border-color: alpha({pal['accent_hex']}, 0.45);
}}
window:not(.xfce4-panel) button:not(.flat):not(.titlebutton):active,
dialog button:not(.flat):not(.titlebutton):active,
messagedialog button:not(.flat):not(.titlebutton):active,
window:not(.xfce4-panel) button:not(.flat):not(.titlebutton):checked,
dialog button:not(.flat):not(.titlebutton):checked,
messagedialog button:not(.flat):not(.titlebutton):checked {{
    background-color: {pal['bg_3']};
    border-color: {pal['accent_hex']};
    color: {pal['accent_hex']};
}}
window:not(.xfce4-panel) button.suggested-action:not(.flat),
dialog button.suggested-action:not(.flat),
messagedialog button.suggested-action:not(.flat) {{
    background-color: {pal['accent_hex']};
    border-color: {pal['accent_hex']};
    color: {pal['bg_0']};
}}
window:not(.xfce4-panel) button.flat,
dialog button.flat,
messagedialog button.flat {{ background-color: transparent; border-color: transparent; }}
window:not(.xfce4-panel) button:disabled,
dialog button:disabled,
messagedialog button:disabled {{ opacity: 0.65; }}


/* Clean Modern Tabs (Notebooks) */
notebook > header {{
    background-color: {pal['bg_1']};
    border-color: {pal['border_hex']};
    padding: 0 4px;
}}

notebook > header > tabs > tab {{
    color: {pal['sub_hex']};
    background-color: transparent;
    background-image: none;
    padding: 3px 11px;
    min-height: 23px;
    margin: 0 2px;
    border-radius: 8px;
    border: none;
    box-shadow: none;
}}

notebook > header > tabs > tab:hover {{
    color: {pal['fg_hex']};
    background-color: {pal['bg_2']};
}}

notebook > header > tabs > tab:checked {{
    color: {pal['accent_hex']};
    background-color: {pal['bg_2']};
    box-shadow: inset 0 -2px 0 {pal['accent_hex']};
}}

notebook > stack {{
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}

/* Tab close controls follow tab state without bringing a button tile. */
notebook > header > tabs > tab button {{
    border: none;
    border-image: none;
    background: transparent;
    box-shadow: none;
    padding: 2px 4px;
    min-width: 16px;
    min-height: 16px;
    color: {pal['sub_hex']};
}}
notebook > header > tabs > tab button:hover {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
}}

/* Keep GTK's scalable check/radio glyphs and state behavior. */
checkbutton check, radiobutton radio {{
    min-width: 16px;
    min-height: 16px;
    padding: 0;
    margin: 0;
    border: 1px solid {pal['sub_hex']};
    background-color: {pal['bg_2']};
    background-image: none;
    box-shadow: none;
}}
checkbutton check {{ border-radius: 4px; margin-right: 6px; }}
radiobutton radio {{ border-radius: 50%; margin-right: 6px; }}
checkbutton check:checked, checkbutton check:indeterminate,
radiobutton radio:checked, radiobutton radio:indeterminate,
checkbutton check:checked:hover, checkbutton check:checked:disabled,
checkbutton check:checked:backdrop,
radiobutton radio:checked:hover, radiobutton radio:checked:disabled,
radiobutton radio:checked:backdrop {{
    background-image: none;
    box-shadow: none;
    background-color: {pal['accent_hex']};
    border-color: {pal['accent_hex']};
    color: {pal['bg_0']};
}}
checkbutton check:disabled, radiobutton radio:disabled {{
    opacity: 0.5;
}}
switch {{
    min-width: 34px;
    min-height: 18px;
    padding: 1px;
    border: 1px solid {pal['border_hex']};
    border-radius: 12px;
    background-image: none;
    background-color: {pal['bg_3']};
    box-shadow: none;
    color: transparent;
}}
switch slider {{
    min-width: 16px;
    min-height: 16px;
    margin: 0;
    border: none;
    border-radius: 50%;
    background-image: none;
    background-color: {pal['sub_hex']};
    box-shadow: none;
}}
switch:checked {{
    background-color: {pal['accent_soft_hex']};
    border-color: {pal['accent_soft_hex']};
}}
switch:checked slider {{ background-color: {pal['fg_hex']}; }}
switch:disabled {{ opacity: 0.5; }}

/* Plain proportional controls; replace the base theme's 32px ripple knobs. */
scale.horizontal {{ padding: 10px 8px; }}
scale.vertical {{ padding: 8px 10px; }}
scale trough {{
    min-width: 4px;
    min-height: 4px;
    border: none;
    border-radius: 2px;
    background-image: none;
    background-color: {pal['border_hex']};
}}
scale highlight,
progressbar progress {{
    background-image: none;
    background-color: {pal['accent_hex']};
    border-radius: 2px;
}}
scale slider,
scale slider:hover,
scale slider:active,
scale slider:disabled,
scale.fine-tune slider {{
    min-width: 12px;
    min-height: 12px;
    margin: -5px;
    padding: 0;
    border: 1px solid {pal['bg_1']};
    border-radius: 50%;
    background-image: none;
    background-color: {pal['accent_hex']};
    box-shadow: none;
    animation: none;
    transition: none;
}}
scale slider:disabled {{ background-color: {pal['sub_hex']}; }}

/* Sleek Thin Scrollbars */
scrollbar {{
    background-color: transparent;
    border: none;
}}

scrollbar slider {{
    background-color: {pal['border_hex']};
    border-radius: 6px;
    min-width: 5px;
    min-height: 5px;
    border: none;
}}

scrollbar slider:hover {{
    background-color: {pal['sub_hex']};
}}

/* Adwaita paints these child surfaces gray on backdrop independently
   of window.background. Keep each surface on the same palette on blur. */
menubar, .menubar, menubar:backdrop, .menubar:backdrop,
textview text, textview text:backdrop,
.thunar .standard-view, .thunar .standard-view:backdrop,
.thunar .standard-view .view, .thunar .standard-view .view:backdrop,
exo-icon-view.view, exo-icon-view.view:backdrop {{
    background-image: none;
    background-color: {pal['bg_0']};
}}
.view:backdrop, iconview:backdrop,
.view text:backdrop, iconview text:backdrop {{
    background-image: none;
    background-color: transparent;
}}
.thunar .standard-view .view:backdrop, exo-icon-view.view:backdrop {{
    background-color: {pal['bg_0']};
}}
.sidebar .view:backdrop, .thunar .sidebar treeview.view:backdrop,
placessidebar list:backdrop {{
    background-color: {pal['bg_1']};
}}
.view:selected:backdrop, iconview:selected:backdrop, row:selected:backdrop,
.thunar .standard-view .view:selected:backdrop,
.thunar .sidebar treeview.view:selected:backdrop {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
}}

/* Exo/xfdesktop temporarily add the rubberband class to the view
   itself. Keep the outline square: Exo only repaints a one-pixel edge
   where old and new rectangles overlap. Rounded edges leave stale pixels. */
rubberband, .rubberband, .view.rubberband,
.content-view rubberband, .content-view .rubberband,
treeview.view rubberband, flowbox rubberband,
.thunar .standard-view .view.rubberband,
.thunar .standard-view .view.rubberband:active,
.thunar .standard-view .view.rubberband:backdrop,
.thunar .standard-view iconview.view.rubberband:selected:backdrop,
.thunar .standard-view exo-icon-view.view.rubberband:selected:backdrop {{
    background-image: none;
    background-color: alpha({pal['accent_hex']}, 0.17);
    border: 1px solid alpha({pal['accent_hex']}, 0.82);
    border-radius: 0;
    box-shadow: none;
    transition: none;
}}

/* Inactive windows keep the same surfaces instead of reverting to base gray. */
window.background:backdrop, dialog.background:backdrop {{
    background-color: {pal['bg_0']}; color: {pal['fg_hex']};
}}
entry:backdrop {{
    background-image: none; background-color: {pal['bg_2']};
    border-color: {pal['border_hex']}; color: {pal['fg_hex']};
}}
headerbar:backdrop, toolbar:backdrop, .titlebar:backdrop {{
    background-image: none; background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}
switch:backdrop {{
    background-image: none; background-color: {pal['bg_3']};
    border-color: {pal['border_hex']};
}}
switch:checked:backdrop {{
    background-image: none; background-color: {pal['accent_soft_hex']};
    border-color: {pal['accent_soft_hex']};
}}
switch:backdrop slider {{
    background-image: none; background-color: {pal['sub_hex']};
    border: none; box-shadow: none;
}}
switch:checked:backdrop slider {{ background-color: {pal['fg_hex']}; }}
scale slider:backdrop {{
    background-image: none; background-color: {pal['accent_hex']};
    border-color: {pal['bg_1']}; box-shadow: none;
}}
checkbutton check:checked:backdrop:disabled,
radiobutton radio:checked:backdrop:disabled {{
    background-image: none; background-color: {pal['accent_hex']};
    color: {pal['bg_0']};
}}

/* --- 4. XFCE Notifications (#XfceNotifyWindow) --- */
#XfceNotifyWindow {{
    background-color: rgba({b1r}, {b1g}, {b1b}, 0.95);
    border: 1px solid {pal['accent_hex']};
    border-radius: 12px;
    color: {pal['fg_hex']};
}}

#XfceNotifyWindow label#summary {{
    color: {pal['accent_hex']};
    font-weight: 800;
}}

#XfceNotifyWindow label#body {{
    color: {pal['fg_hex']};
}}

/* --- 5. Terminal Inner Breathing Room (VTE Padding) --- */
vte-terminal {{
    padding: 12px 15px;
}}

/* --- 6. Client-Side Decorated (CSD) Windows, Menus & Tooltips --- */
window.csd:not(.maximized):not(.fullscreen):not(.tiled),
window.csd:not(.maximized):not(.fullscreen):not(.tiled) decoration {{
    border-radius: 12px;
    border: 1px solid {pal['border_hex']};
}}

window.csd:not(.maximized):not(.fullscreen):not(.tiled) headerbar,
window.csd:not(.maximized):not(.fullscreen):not(.tiled) .titlebar {{
    background-color: {pal['bg_1']};
    color: {pal['fg_hex']};
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    border-bottom: 1px solid {pal['border_hex']};
}}

menu,
.menu,
.context-menu,
popover.background,
tooltip.background {{
    background-color: {pal['bg_1']};
    border: 1px solid {pal['border_hex']};
    border-radius: 12px;
    color: {pal['fg_hex']};
    padding: 4px;
}}

menuitem {{
    border-radius: 6px;
    padding: 5px 8px;
    color: {pal['fg_hex']};
}}

menuitem:hover {{
    background-color: {pal['bg_3']};
    color: {pal['accent_hex']};
}}
"""



GTK_COLOR_NAMES = {
    'bg_0': '@theme_bg_color', 'bg_1': '@theme_base_color',
    'bg_2': '@galinia_surface_alt', 'bg_3': '@theme_selected_bg_color',
    'fg_hex': '@theme_fg_color', 'sub_hex': '@galinia_muted',
    'border_hex': '@borders', 'accent_hex': '@theme_selected_fg_color',
}


def symbolic_gtk_colors(css, palette):
    for key, name in GTK_COLOR_NAMES.items():
        css = css.replace(palette[key], name)
    return css


def build_native_overrides(pal: dict):
    # User-priority CSS is needed for utilities which install their own
    # application-priority styling. Keep this layer limited to native surfaces.
    pal = GTK_COLOR_NAMES
    return f"""
/* Galinia native dialog/component layer: one palette, above app theme resets. */
dialog.background, messagedialog.background {{
    background-image: none;
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
    border: 1px solid {pal['border_hex']};
    border-radius: 16px;
}}
.dialog-vbox, .dialog-action-area,
dialog > box, messagedialog > box,
popover.background > box {{
    background-image: none;
    background-color: transparent;
}}
.dialog-action-area {{ padding: 10px 14px; }}
.dialog-action-area button {{ border-radius: 10px; padding: 7px 16px; }}
.xfsm-logout-dialog.keycap {{
    background-image: none;
    background-color: transparent;
    color: {pal['fg_hex']};
    border: none;
    border-radius: 20px;
    padding: 0;
    box-shadow: none;
    font-family: "Noto Sans", sans-serif;
    font-size: 13px;
}}
.xfsm-logout-dialog.keycap > box {{
    background-image: none;
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
    border: 1px solid {pal['border_hex']};
    border-radius: 20px;
    padding: 16px;
}}
.xfsm-logout-dialog .dialog-vbox,
.xfsm-logout-dialog .dialog-action-area {{ background-color: transparent; }}
.xfsm-logout-dialog .xfsm-logout-label {{ color: {pal['fg_hex']}; padding: 4px 0 12px; }}
.xfsm-logout-dialog separator {{ background-color: {pal['border_hex']}; min-height: 1px; opacity: 0.45; }}
.xfsm-logout-dialog.keycap .xfsm-logout-buttons button:not(.titlebutton) {{
    background-image: none;
    background-color: {pal['bg_1']};
    color: {pal['fg_hex']};
    border: 1px solid {pal['border_hex']};
    border-radius: 14px;
    padding: 12px 14px;
    min-width: 84px;
    min-height: 76px;
    box-shadow: none;
}}
.xfsm-logout-dialog.keycap .xfsm-logout-buttons button:not(.titlebutton):hover {{
    background-color: {pal['bg_2']};
    border-color: {pal['accent_hex']};
}}
.xfsm-logout-dialog.keycap .xfsm-logout-buttons button:not(.titlebutton):focus {{
    outline: 2px solid {pal['accent_hex']};
    outline-offset: 2px;
}}
.xfsm-logout-dialog.keycap .xfsm-logout-buttons button:not(.titlebutton):disabled {{
    background-color: {pal['bg_0']};
    color: {pal['sub_hex']};
    border-color: alpha({pal['border_hex']}, 0.5);
    opacity: 0.45;
}}
.xfsm-logout-dialog .xfsm-logout-buttons image {{ -gtk-icon-transform: scale(0.82); }}
.xfsm-logout-dialog .dialog-action-area button {{ background-image: none; background-color: {pal['bg_2']}; color: {pal['fg_hex']}; border: 1px solid {pal['border_hex']}; border-radius: 10px; padding: 7px 18px; }}
/* Native settings and chooser containers must not restore light/square blocks. */
filechooser, filechooser .view, .xfce4-settings-manager {{ background-color: {pal['bg_0']}; color: {pal['fg_hex']}; }}
filechooser placessidebar, stacksidebar list {{ background-color: {pal['bg_1']}; color: {pal['fg_hex']}; }}
stacksidebar row {{ border-radius: 8px; padding: 7px 10px; }}
stacksidebar row:selected {{ background-color: {pal['bg_3']}; color: {pal['accent_hex']}; }}
frame > border {{ border: 1px solid {pal['border_hex']}; border-radius: 10px; box-shadow: none; }}
expander title {{ padding: 6px 8px; color: {pal['fg_hex']}; }}
expander arrow {{ color: {pal['accent_hex']}; }}
combobox button {{ border-radius: 9px; }}
menu, .context-menu, popover.background {{ background-color: {pal['bg_1']}; color: {pal['fg_hex']}; border: 1px solid {pal['border_hex']}; border-radius: 12px; }}
menuitem {{ border-radius: 7px; padding: 6px 10px; }}
menuitem:hover {{ background-color: {pal['bg_3']}; color: {pal['accent_hex']}; }}
tooltip.background {{ background-color: {pal['bg_1']}; color: {pal['fg_hex']}; border: 1px solid {pal['border_hex']}; border-radius: 9px; padding: 7px 10px; }}
"""


def patch_base_gtk_theme(pal: dict):
    # GTK's bundled base supplies scalable state glyphs and complete keyboard,
    # disabled, hover, focus and accessibility behavior. No bitmap theme assets.
    base = '@import url("resource:///org/gtk/libgtk/theme/Adwaita/gtk-contained-dark.css");\n'
    atomic_write(GTK3_THEME_DIR / "gtk.css", base + build_custom_gtk3_css(pal) + build_native_overrides(pal))


def write_user_gtk_css(pal: dict):
    gtk3_css = build_custom_gtk3_css(pal)
    USER_GTK3_CSS.parent.mkdir(parents=True, exist_ok=True)
    # A few legacy utilities load their own application-priority notebook CSS.
    gtk3_compat = f"""
headerbar .title, headerbar .subtitle,
.titlebar .title, .titlebar .subtitle {{
    opacity: 0;
    text-shadow: none;
}}
headerbar, .titlebar {{
    min-height: 28px;
    padding: 0 6px;
}}
headerbar button.titlebutton, .titlebar button.titlebutton {{
    min-width: 24px;
    min-height: 24px;
    padding: 0 3px;
    margin: 0;
    border-radius: 6px;
}}
/* Thunar uses ACTIVE or SELECTED on the view to tint icons. The class
   matches both Exo icon views and GTK tree views, regardless of node name. */
.standard-view .view:active,
.standard-view .view:selected,
.standard-view .view:selected:active,
.standard-view .view:selected:backdrop {{
    background-color: transparent;
}}
.standard-view .view:selected,
.standard-view .view:selected:active,
.standard-view .view:selected:backdrop {{
    background-image: image({pal['bg_3']});
    color: {pal['accent_hex']};
}}
.standard-view .view.rubberband,
.standard-view .view.rubberband:active,
.standard-view .view.rubberband:selected,
.standard-view .view.rubberband:selected:active,
.standard-view .view.rubberband:selected:backdrop {{
    background-color: alpha({pal['accent_hex']}, 0.17);
    background-image: none;
    border: 1px solid alpha({pal['accent_hex']}, 0.82);
    border-radius: 0;
    box-shadow: none;
    transition: none;
}}
notebook, notebook > header, notebook > stack, notebook > stack:not(:only-child) {{
    background: {pal['bg_0']};
    border-color: {pal['border_hex']};
    box-shadow: none;
}}
notebook > header > tabs > tab {{
    color: {pal['sub_hex']};
}}
notebook > header > tabs > tab:checked {{
    background: {pal['bg_2']};
    color: {pal['accent_hex']};
    box-shadow: inset 0 -2px {pal['accent_hex']};
}}
"""
    atomic_write(USER_GTK3_CSS, symbolic_gtk_colors(gtk3_compat, pal) + build_native_overrides(pal))

    gtk4_css = f"""/* Galinia shared surface and control style (GTK 4.0) */
@define-color theme_fg_color {pal['fg_hex']};
@define-color theme_text_color {pal['fg_hex']};
@define-color theme_bg_color {pal['bg_0']};
@define-color theme_base_color {pal['bg_1']};
@define-color theme_selected_bg_color {pal['bg_3']};
@define-color theme_selected_fg_color {pal['accent_hex']};

*,
entry,
text,
textview {{
    caret-color: #ffffff;
}}

window.background,
dialog.background {{
    background-color: {pal['bg_0']};
    color: {pal['fg_hex']};
}}

window.csd:not(.maximized):not(.fullscreen):not(.tiled) {{
    border-radius: 12px;
    border: 1px solid {pal['border_hex']};
}}

headerbar,
.titlebar {{
    background-color: {pal['bg_0']};
    background-image: none;
    color: {pal['fg_hex']};
    border-bottom: 1px solid {pal['border_hex']};
}}

headerbar windowtitle .title, headerbar windowtitle .subtitle {{
    opacity: 0;
}}
headerbar > windowhandle > box {{
    min-height: 30px;
    padding: 0 6px;
}}
headerbar windowcontrols button {{
    min-width: 24px;
    min-height: 24px;
    padding: 0 3px;
    border-radius: 6px;
}}
notebook > header > tabs > tab {{
    min-height: 23px;
    padding: 3px 11px;
}}
notebook > header > tabs > tab:checked {{
    background: transparent;
    box-shadow: inset 0 -2px {pal['accent_hex']};
}}

/* Keep editor and menu surfaces stable when focus moves to another window. */
menubar, menubar:backdrop, popover.menubar:backdrop,
textview, textview:backdrop, textview text, textview text:backdrop {{
    background-image: none;
    background-color: {pal['bg_0']};
}}

rubberband {{
    background-color: alpha({pal['accent_hex']}, 0.17);
    border: 1px solid alpha({pal['accent_hex']}, 0.82);
    border-radius: 0;
    box-shadow: none;
    transition: none;
}}

button {{ background-image: none; background-color: {pal['bg_2']}; color: {pal['fg_hex']}; border: 1px solid {pal['border_hex']}; border-radius: 9px; box-shadow: none; }}
button:hover {{ background-color: {pal['bg_3']}; }}
button.flat {{ background-color: transparent; border-color: transparent; }}
button.suggested-action {{ background-color: {pal['accent_hex']}; color: {pal['bg_0']}; }}
entry {{ background-color: {pal['bg_1']}; color: {pal['fg_hex']}; border: 1px solid {pal['border_hex']}; border-radius: 9px; padding: 5px 10px; }}

popover.background > contents {{
    background-color: {pal['bg_1']};
    border: 1px solid {pal['border_hex']};
    border-radius: 12px;
    color: {pal['fg_hex']};
}}
"""
    USER_GTK4_CSS.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(USER_GTK4_CSS, gtk4_css)


def update_xfwm4_theme(pal: dict):
    """
    Uses a clean, deep obsidian titlebar (#0b0b0e) and subtle dark graphite 1px border (#23232c)
    so the window frame around the #000000 terminal looks sleek and seamless instead of brown/yellow!
    """
    if not XFWM4_DIR.exists():
        return

    bg_act = "#000000"
    bg_inact = "#000000"
    frame_act = pal["border_hex"]
    frame_inact = pal["bg_2"]
    bot_line = bg_act
    accent = pal["accent_hex"]
    fg_act = pal["fg_hex"]
    fg_inact = pal["sub_hex"]
    sel_fg = pal["bg_0"]

    themerc = (
        f"# Blacklight-Ultra-Rounded (Sleek Obsidian Window Frame)\n"
        f"active_text_color=#000000\n"
        f"active_text_shadow_color=#000000\n"
        f"inactive_text_color=#000000\n"
        f"inactive_text_shadow_color=#000000\n"
        f"title_shadow_active=false\n"
        f"title_shadow_inactive=false\n"
        f"full_width_title=true\n"
        f"title_vertical_offset_active=-1000\n"
        f"title_vertical_offset_inactive=-1000\n"
        f"button_offset=9\n"
        f"button_spacing=2\n"
        f"shadow_delta_height=0\n"
        f"shadow_delta_width=0\n"
        f"shadow_delta_x=0\n"
        f"shadow_delta_y=0\n"
        f"shadow_opacity=100\n"
        f"show_app_icon=false\n"
        f"show_popup_shadow=false\n"
        f"button_layout=|HMC\n"
        f"sync_to_vblank=false\n"
        f"vblank_mode=none\n"
        f"raise_delay=200\n"
        f"focus_delay=200\n"
        f"double_click_time=200\n"
        f"title_alignment=center\n"
    )
    (XFWM4_DIR / "themerc").write_text(themerc, encoding="utf-8")

    for i in range(1, 6):
        (XFWM4_DIR / f"title-{i}-active.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="32" viewBox="0 0 2 32">'
            f'<rect width="2" height="32" fill="{bg_act}"/>'
            f'<rect width="2" height="1" fill="{frame_act}"/>'
            f'<rect y="31" width="2" height="1" fill="{bot_line}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )
        (XFWM4_DIR / f"title-{i}-inactive.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="32" viewBox="0 0 2 32">'
            f'<rect width="2" height="32" fill="{bg_inact}"/>'
            f'<rect width="2" height="1" fill="{frame_inact}"/>'
            f'<rect y="31" width="2" height="1" fill="{bg_act}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )

    for extra in ["menu", "shade", "shade-toggled", "stick", "stick-toggled"]:
        for state, bg_c, hi_c in [
            ("active", bg_act, frame_act),
            ("prelight", bg_act, frame_act),
            ("pressed", bg_act, frame_act),
            ("inactive", bg_inact, frame_inact),
        ]:
            (XFWM4_DIR / f"{extra}-{state}.svg").write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="32" viewBox="0 0 4 32">'
                f'<rect width="4" height="32" fill="{bg_c}"/>'
                f'<rect width="4" height="1" fill="{hi_c}"/>'
                f'</svg>\n',
                encoding="utf-8",
            )

    (XFWM4_DIR / "top-left-active.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="32" viewBox="0 0 10 32">'
        f'<path fill="{bg_act}" d="M0 32V10A10 10 0 0 1 10 0V32Z"/>'
        f'<path fill="none" stroke="{frame_act}" stroke-width="1" d="M0.5 32V10A9.5 9.5 0 0 1 10 0.5"/>'
        f'</svg>\n',
        encoding="utf-8",
    )
    (XFWM4_DIR / "top-left-inactive.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="32" viewBox="0 0 10 32">'
        f'<path fill="{bg_inact}" d="M0 32V10A10 10 0 0 1 10 0V32Z"/>'
        f'<path fill="none" stroke="{frame_inact}" stroke-width="1" d="M0.5 32V10A9.5 9.5 0 0 1 10 0.5"/>'
        f'</svg>\n',
        encoding="utf-8",
    )
    (XFWM4_DIR / "top-right-active.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="32" viewBox="0 0 10 32">'
        f'<path fill="{bg_act}" d="M0 0A10 10 0 0 1 10 10V32H0Z"/>'
        f'<path fill="none" stroke="{frame_act}" stroke-width="1" d="M0 0.5A9.5 9.5 0 0 1 9.5 10V32"/>'
        f'</svg>\n',
        encoding="utf-8",
    )
    (XFWM4_DIR / "top-right-inactive.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="32" viewBox="0 0 10 32">'
        f'<path fill="{bg_inact}" d="M0 0A10 10 0 0 1 10 10V32H0Z"/>'
        f'<path fill="none" stroke="{frame_inact}" stroke-width="1" d="M0 0.5A9.5 9.5 0 0 1 9.5 10V32"/>'
        f'</svg>\n',
        encoding="utf-8",
    )

    for state, border in (("active", frame_act), ("inactive", frame_inact)):
        for side in ("left", "right"):
            (XFWM4_DIR / f"{side}-{state}.svg").write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="2"><rect width="1" height="2" fill="{border}"/></svg>\n',
                encoding="utf-8",
            )
        (XFWM4_DIR / f"bottom-{state}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="6"><rect width="2" height="6" fill="{bg_act}"/><path d="M0 5.5H2" stroke="{border}"/></svg>\n',
            encoding="utf-8",
        )
        for side in ("left", "right"):
            transform = "" if side == "left" else ' transform="translate(6 0) scale(-1 1)"'
            (XFWM4_DIR / f"bottom-{side}-{state}.svg").write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="6" height="6"><g{transform}>'
                f'<path d="M0 0H6V6A6 6 0 0 1 0 0Z" fill="{bg_act}"/>'
                f'<path d="M0.5 0A5.5 5.5 0 0 0 6 5.5" fill="none" stroke="{border}"/></g></svg>\n',
                encoding="utf-8",
            )

    def write_btn(name, path_d, is_close=False):
        (XFWM4_DIR / f"{name}-active.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="32" viewBox="0 0 30 32">'
            f'<rect width="30" height="32" fill="{bg_act}"/>'
            f'<rect width="30" height="1" fill="{frame_act}"/>'
            f'<rect y="31" width="30" height="1" fill="{bot_line}"/>'
            f'<path fill="{fg_act}" d="{path_d}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )
        (XFWM4_DIR / f"{name}-inactive.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="32" viewBox="0 0 30 32">'
            f'<rect width="30" height="32" fill="{bg_inact}"/>'
            f'<rect width="30" height="1" fill="{frame_inact}"/>'
            f'<rect y="31" width="30" height="1" fill="{bg_act}"/>'
            f'<path fill="{fg_inact}" d="{path_d}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )
        hover_bg = accent if is_close else pal["bg_3"]
        hover_fg = sel_fg if is_close else accent
        (XFWM4_DIR / f"{name}-prelight.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="32" viewBox="0 0 30 32">'
            f'<rect width="30" height="32" fill="{bg_act}"/>'
            f'<rect width="30" height="1" fill="{frame_act}"/>'
            f'<rect y="31" width="30" height="1" fill="{bot_line}"/>'
            f'<rect x="5" y="6" width="20" height="20" rx="5" fill="{hover_bg}"/>'
            f'<path fill="{hover_fg}" d="{path_d}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )
        (XFWM4_DIR / f"{name}-pressed.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="30" height="32" viewBox="0 0 30 32">'
            f'<rect width="30" height="32" fill="{bg_act}"/>'
            f'<rect width="30" height="1" fill="{frame_act}"/>'
            f'<rect x="5" y="6" width="20" height="20" rx="5" fill="{frame_act}"/>'
            f'<path fill="{fg_act}" d="{path_d}"/>'
            f'</svg>\n',
            encoding="utf-8",
        )

    write_btn("close", "M19.5 12.56L18.44 11.5 15 14.94 11.56 11.5 10.5 12.56 13.94 16 10.5 19.44 11.56 20.5 15 17.06 18.44 20.5 19.5 19.44 16.06 16z", is_close=True)
    write_btn("maximize", "M11 11h3.5v1.5h-2v2H11V11zm8 0v3.5h-1.5v-2h-2V11H19zm-8 10v-3.5h1.5v2h2V21H11zm8 0h-3.5v-1.5h2v-2H19V21z")
    write_btn("maximize-toggled", "M11 11h3.5v1.5h-2v2H11V11zm8 0v3.5h-1.5v-2h-2V11H19zm-8 10v-3.5h1.5v2h2V21H11zm8 0h-3.5v-1.5h2v-2H19V21z")
    write_btn("hide", "m11 16.5h8v1.5h-8z")


def reload_live_desktop(native_settings=None):
    # Wayland GTK reads desktop/portal settings, not X11's XSettings channel.
    if native_settings is None:
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup('org.gnome.desktop.interface', True) if source else None
        native_settings = Gio.Settings.new_full(schema, None, None) if schema else None
    # Identical aliases trigger reload without transient font/geometry changes.
    for channel, prop, base in [
        ("xsettings", "/Net/ThemeName", "Galinia"),
        ("xfwm4", "/general/theme", "Galinia"),
    ]:
        current = subprocess.check_output(
            ["xfconf-query", "-c", channel, "-p", prop], text=True, timeout=5
        ).strip()
        if channel == 'xsettings' and native_settings is not None:
            current = native_settings.get_string('gtk-theme')
        alias = base + "-Live"
        target = base if current == alias else alias
        subprocess.run(["xfconf-query", "-c", channel, "-p", prop, "-s", target],
                       check=True, timeout=5)
        if channel == 'xsettings' and native_settings is not None:
            if not native_settings.set_string('gtk-theme', target):
                raise RuntimeError('Native Wayland theme preference could not be updated.')
            Gio.Settings.sync()

    # Notifyd caches its theme provider; changing the generated file alone does
    # not refresh it. Only toggle our aliases, preserving user-selected themes.
    notify = subprocess.run(['xfconf-query', '-c', 'xfce4-notifyd', '-p', '/theme'],
                            capture_output=True, text=True, timeout=5)
    current = notify.stdout.strip()
    if notify.returncode == 0 and current in ('Galinia', 'Galinia-Live'):
        target = 'Galinia' if current == 'Galinia-Live' else 'Galinia-Live'
        subprocess.run(['xfconf-query', '-c', 'xfce4-notifyd', '-p', '/theme', '-s', target],
                       check=True, timeout=5)


def update_terminal_palette(pal: dict):
    settings = {
        "color-background": pal["bg_0"],
        "color-foreground": pal["fg_hex"],
        "color-bold": pal["accent_hex"],
        "color-cursor": pal["accent_hex"],
        "color-cursor-foreground": pal["bg_0"],
        "color-selection": pal["bg_3"],
        "tab-activity-color": pal["accent_hex"],
    }
    for key, value in settings.items():
        subprocess.run(
            ["xfconf-query", "-c", "xfce4-terminal", "-p", f"/{key}",
             "-n", "-t", "string", "-s", value],
            check=True, timeout=5,
        )



def update_kitty_palette(pal):
    directory = HOME / ".config/kitty"
    if not (directory / "kitty.conf").is_file():
        return
    if "# galinia-color-mode: fixed" in (directory / "kitty.conf").read_text():
        return
    colors = {
        "background": pal["bg_0"], "foreground": pal["fg_hex"],
        "cursor": pal["accent_hex"], "cursor_text_color": pal["bg_0"],
        "selection_background": pal["bg_3"], "selection_foreground": pal["fg_hex"],
    }
    atomic_write(directory / "colors.conf", "".join(
        f"{name} {value}\n" for name, value in colors.items()
    ))
    # Kitty supports SIGUSR1 for reloading configuration in existing windows.
    subprocess.run(["pkill", "-USR1", "-u", str(os.getuid()), "-x", "kitty"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)


def update_labwc_theme(pal):
    theme = HOME / ".local/share/themes/Galinia/openbox-3"
    theme.mkdir(parents=True, exist_ok=True)
    properties = {
        "border.width": "1",
        "window.titlebar.padding.height": "2",
        "window.button.height": "24",
        "window.button.width": "27",
        "window.active.title.bg.color": "#000000",
        "window.inactive.title.bg.color": "#000000",
        "window.active.title.bg": "Solid",
        "window.inactive.title.bg": "Solid",
        "window.label.text.justify": "center",
        "osd.bg.color": "#151b24f5",
        "osd.border.width": "1",
        "osd.border.color": pal["border_hex"],
        "osd.window-switcher.style-thumbnail.width.max": "85%",
        "osd.window-switcher.style-thumbnail.padding": "16",
        "osd.window-switcher.style-thumbnail.item.width": "240",
        "osd.window-switcher.style-thumbnail.item.height": "190",
        "osd.window-switcher.style-thumbnail.item.padding": "12",
        "osd.window-switcher.style-thumbnail.item.icon.size": "32",
        "osd.window-switcher.style-thumbnail.item.active.border.width": "2",
        "osd.window-switcher.style-thumbnail.item.active.border.color": pal["accent_hex"],
        "osd.window-switcher.style-thumbnail.item.active.bg.color": pal["bg_3"],
        "osd.label.text.color": pal["fg_hex"],
        "window.button.hover.bg.corner-radius": "8",
        "window.active.border.color": "#000000",
        "window.inactive.border.color": "#000000",
        "window.active.label.text.color": "#000000",
        "window.inactive.label.text.color": "#000000",
        "window.active.button.unpressed.image.color": pal["accent_hex"],
        "window.inactive.button.unpressed.image.color": pal["fg_hex"],
    }
    atomic_write(theme / "themerc", "".join(
        f"{key}: {value}\n" for key, value in properties.items()
    ))
    if os.environ.get("XDG_SESSION_TYPE") == "wayland" and os.environ.get("LABWC_PID"):
        subprocess.run(["labwc", "--reconfigure"], check=True, timeout=5)


def sync_now() -> dict:
    wp = get_active_wallpaper()
    pal = preferences.apply_palette(extract_palette_from_wallpaper(wp), preferences.load())
    PALETTE_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write(PALETTE_JSON, json.dumps(pal, indent=2))
    patch_base_gtk_theme(pal)
    write_user_gtk_css(pal)
    atomic_write(HOME / ".local/share/themes/Galinia/xfce-notify-4.0/gtk.css", theme_css(pal))
    update_xfwm4_theme(pal)
    update_labwc_theme(pal)
    update_terminal_palette(pal)
    update_kitty_palette(pal)
    reload_live_desktop()
    print(f"Synced system theme to wallpaper: {wp.name} (mono={pal['is_mono']}, bg={pal['bg_0']}, accent={pal['accent_hex']})", flush=True)
    return pal


def watch_loop():
    Xfconf.init()
    channel = Xfconf.Channel.get("xfce4-desktop")
    pending = [0]
    last = [None]
    mirrored = {}

    def refresh():
        pending[0] = 0
        try:
            wp = get_active_wallpaper()
            settings = preferences.load()
            signature = (str(wp), wp.stat().st_mtime_ns, settings['accent_mode'], settings['fixed_accent'])
            share_wallpaper(channel, wp, mirrored)
            if signature != last[0]:
                sync_now()
                last[0] = signature
        except Exception as exc:
            print(f"Wallpaper sync failed: {exc}", file=sys.stderr, flush=True)
        return False

    def changed(channel, prop, value):
        if not prop.endswith("/last-image") or not isinstance(value, str) or not Path(value).is_file():
            return
        if mirrored.pop(prop, None) == value:
            return
        if Path(value) != get_active_wallpaper():
            PALETTE_DIR.mkdir(parents=True, exist_ok=True)
            atomic_write(SHARED_WALLPAPER, value + "\n")
        if pending[0]:
            GLib.source_remove(pending[0])
        pending[0] = GLib.timeout_add(350, refresh)

    channel.connect("property-changed", changed)
    directory = preferences.config_path().parent
    directory.mkdir(parents=True, exist_ok=True)
    monitor = Gio.File.new_for_path(str(directory)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)

    def preference_changed(monitor, file, other_file, event):
        names = [item.get_basename() for item in (file, other_file) if item is not None]
        if preferences.config_path().name not in names:
            return
        if pending[0]:
            GLib.source_remove(pending[0])
        pending[0] = GLib.timeout_add(350, refresh)

    monitor.connect('changed', preference_changed)
    refresh()
    GLib.MainLoop().run()


if __name__ == "__main__":
    if "--watch" in sys.argv:
        watch_loop()
    else:
        sync_now()
