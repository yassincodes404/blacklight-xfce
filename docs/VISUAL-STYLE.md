# Galinia visual style

The public GTK/window theme is now named Galinia. Relative theme aliases keep
the established generated backend and its existing resources compatible, while
Appearance settings and fresh profiles show the Galinia name. Papirus-Dark
remains the shared icon family; no per-app icon overrides or artwork replacements
are added. Native dark-mode preference was already enabled on the reference
system and is retained.

The shared GTK3 and GTK4 styles use charcoal surfaces, softer entries and buttons,
rounded tabs and popovers, and readable wallpaper-derived accents. Monochrome
wallpapers receive a restrained lilac accent. Window captions remain hidden as
requested earlier; labwc's corner radius is now 12. GTK titlebars retain their
normal controls. Applications with independent UI engines retain their own
layouts; this does not rewrite browser content or inject CSS into Electron apps.

The panel keeps a transparent full-width backdrop and transparent task buttons.
Clock and status controls use stable dark rounded capsules, rather than a fill
that appears only on hover. The clock sits between two expanding separators;
its precise position depends on the widths of the left and right controls.
Existing app, tray, notification, sound and battery controls remain available.
Native calendar styling covers the month header, arrow states, weekday labels,
adjacent-month dates and selected-day contrast, with more legible cell spacing.
The calendar remains the panel's built-in GTK calendar, with no new daemon.

Kitty retains its pure black background and Catppuccin pastel text, with more
padding and a quiet top tab strip. A native two-line Bash prompt shows the path
and a coloured arrow, including the last failure status. It performs no external
commands per prompt. Existing PROMPT_COMMAND hooks and personal .bashrc contents
are preserved; the installer and fresh-account initializer merge a single
managed source block instead of replacing the shell configuration. Existing
shells keep their current prompt until a new shell is started or the prompt
helper is sourced. Other shells are not replaced or forced to Bash.

The wallpaper carousel now uses an actual Gaussian blur, computed once per
wallpaper change at a bounded working resolution and smoothly scaled. This
replaces the visibly blocky low-resolution enlargement. Pillow is included in
the desktop dependency manifest. The work runs in the existing bounded image
worker pool; there is no continuous blur/render loop or new background service.

The reference account's managed files and panel configuration were backed up in
~/.local/state/galinia/visual-repairs before changes. Existing app processes were
not restarted; only the panel and wallpaper styling service were refreshed.
The terminal preview used a separate disposable Kitty window.

Validation includes native GTK3 and GTK4 CSS parsing, a real Kitty launch, a
native calendar rendering, a real fullscreen carousel rendering, shell hook and
merge tests, blur smoothness/size checks, configuration validation and the full
repository test suite. Actual X11-session presentation still needs a session
check; these live visual checks used Wayland.
