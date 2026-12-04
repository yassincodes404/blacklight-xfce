"""Wallpaper catalogue and reversible XFCE wallpaper changes; no GUI dependency."""
import os
import hashlib
import re
from pathlib import Path
import tempfile

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.avif'}


def catalogue(folder, limit=10000):
    images = []
    for directory, children, files in os.walk(folder, followlinks=False):
        children[:] = sorted(name for name in children if not name.startswith('.'))
        for name in sorted(files):
            path = Path(directory) / name
            if not name.startswith('.') and path.suffix.lower() in EXTENSIONS and path.is_file():
                images.append(path)
                if len(images) >= limit:
                    return images
    return images


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.wallpaper-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class Selection:
    def __init__(self, channel, shared):
        self.channel = channel
        self.shared = Path(shared)
        self.original = None

    def apply(self, image):
        image = Path(image).resolve(strict=True)
        if image.suffix.lower() not in EXTENSIONS or not image.is_file():
            raise ValueError('Choose a supported wallpaper image.')
        properties = self.channel.get_properties('/backdrop')
        targets = sorted(key for key in properties if key.endswith('/last-image'))
        if not targets:
            raise RuntimeError('No desktop wallpaper targets are available. Open Desktop settings first.')
        snapshot = {key: value for key, value in properties.items()
                    if key.endswith(('/last-image', '/backdrop-cycle-enable'))}
        shared = self.shared.read_text() if self.shared.exists() else None
        if self.original is None:
            self.original = (snapshot, shared)
        try:
            atomic_write(self.shared, str(image) + '\n')
            for key in targets:
                cycle = key.rsplit('/', 1)[0] + '/backdrop-cycle-enable'
                if cycle in properties and properties[cycle] and not self.channel.set_bool(cycle, False):
                    raise RuntimeError('Could not pause the wallpaper slideshow.')
                if not self.channel.set_string(key, str(image)):
                    raise RuntimeError('Could not apply the wallpaper to every desktop.')
        except Exception:
            self.restore(snapshot, shared)
            raise
        return image

    def restore(self, properties, shared):
        # Restore the shared choice before emitting desktop change events.
        if shared is None:
            self.shared.unlink(missing_ok=True)
        else:
            atomic_write(self.shared, shared)
        failed = []
        for key, value in properties.items():
            write = self.channel.set_bool if key.endswith('/backdrop-cycle-enable') else self.channel.set_string
            if not write(key, value):
                failed.append(key)
        if failed:
            raise RuntimeError('Some desktop settings could not be restored; review Desktop settings.')

    def undo(self):
        if self.original is not None:
            self.restore(*self.original)
            self.original = None


def thumbnail_key(image, width=205, height=124):
    image = Path(image).resolve(strict=True)
    info = image.stat()
    identity = f'{image}\0{info.st_mtime_ns}\0{info.st_size}\0cover-{width}x{height}-v1'
    return hashlib.sha256(identity.encode()).hexdigest()


def wallpaper_title(path):
    text = re.sub(r'^wallz_', '', Path(path).stem)
    text = re.sub(r'_\d+\..*$', '', text)
    return text.replace('_', ' ')


def themed_collection(folder, active=''):
    themes = {}
    for path in sorted(Path(folder).glob('wallz_*')):
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            name = wallpaper_title(path)
            if name not in themes or str(path) == active:
                themes[name] = path
    return list(themes.values())
