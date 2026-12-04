# Wallpaper gallery and window switching

Super+Shift+W opens Galinia’s wallpaper carousel overlay. It uses large rounded
image cards in a horizontal translucent band over a static soft-focus version
of the active wallpaper. It follows the supplied carousel reference rather than
opening a conventional settings window.

Left/Right moves the selection; clicking applies a card while keeping the overlay
open, Enter applies and closes, and Escape closes without another change. Undo
restores the original selection. Theme variants are grouped into distinct
carousel choices, retaining the active variant when present. On smaller displays
the row adapts to fewer cards. Browse all opens the complete searchable gallery
without grouping; the gallery is also available with galinia-wallpapers --gallery.

The overlay uses GTK layer shell on Wayland with keyboard focus and no exclusive
work-area reservation; X11 uses a temporary fullscreen window. The backdrop uses a real Gaussian blur computed on a bounded half-HD image,
then smoothly scaled to the output. It is calculated only when the wallpaper
changes, not continuously, and does not capture other windows. Rounded card masks are generated only when loading cards.
Completed image futures are released and old queued card work is cancelled.
No gallery or carousel service remains after closing.

The Appearance page in Control Center and the apps menu open the carousel too.

The full gallery presents real image previews with search, a folder selector
and Previous/Next navigation. Pictures/walls is
preferred when present; built-in backgrounds and custom folders are available.
No images are fetched online or copied into the repository.

Clicking a preview applies that image through XFCE's desktop settings and the
shared wallpaper path used by Galinia's palette synchronizer. Active slideshow
properties are paused so they cannot immediately replace the chosen image. Undo
restores the initial wallpaper choices, shared path and slideshow flags. Done or
Escape closes the picker while keeping the selected wallpaper. A failed apply
attempt rolls back the captured desktop properties and shared path.

Previews are center-cropped to fill their cards and loaded by two worker threads,
24 images per page. Tiles appear when their real previews are ready, without
placeholder icons. A small JPEG thumbnail cache uses image path, nanosecond mtime
and file size for invalidation. PNG alpha is composited to RGB before JPEG
encoding. The cache retains at most approximately 512 entries after cleanup and
can be deleted safely from ~/.cache/galinia/wallpapers. Closing the picker cancels
queued work; there is no wallpaper-gallery daemon. Extremely large or unsupported
images are reported as unavailable previews rather than displayed as fake images.

On labwc 0.9.3, Alt+Tab now uses the compositor's native thumbnail grid, with
240×190 cards, 32-pixel icons, window titles, a readable dark surface and the
current accent as the selection outline. Alt+Shift+Tab cycles backward. It uses
the focused display and recent-focus ordering. Full-window raise previews and
large screen outlines are disabled, so cycling does not shuffle the desktop
behind the grid. Escape cancels selection. XFWM's X11 switcher is retained; the
wallpaper gallery shortcut is configured in both session backends.

The reference Wayland session was tested with actual Alt+Tab, then Escape to
cancel; the native thumbnail grid was visually verified. Super+Shift+W launched
the installed gallery and Escape dismissed it without changing the wallpaper.
The gallery was rendered against the user's existing collection. Apply/Undo and
rollback behavior were tested against isolated desktop settings, including a
native RGBA thumbnail regression test. Prior managed files and labwc configuration
were backed up under ~/.local/state/galinia/navigation-repairs before deployment.

Compositor options are documented at:
https://github.com/labwc/labwc/blob/0.9.3/docs/labwc-config.5.scd
https://github.com/labwc/labwc/blob/0.9.3/docs/labwc-theme.5.scd

The fullscreen carousel was visually checked against the supplied reference on
Wayland, including rounded alpha corners and distinct theme cards. The live
shortcut was checked again after changing its default from gallery to carousel.
