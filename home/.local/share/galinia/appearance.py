"""Small rendering helpers shared by Galinia's on-demand desktop UI."""
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def blurred_backdrop(image, size):
    # Work at half HD, then scale smoothly. This is a real Gaussian blur,
    # calculated only on wallpaper changes, not a low-resolution pixelation.
    width = min(960, size[0])
    height = max(1, round(width * size[1] / size[0]))
    canvas = ImageOps.fit(image.convert('RGB'), (width, height), method=Image.Resampling.LANCZOS)
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius=16))
    canvas = ImageEnhance.Brightness(canvas).enhance(0.78)
    return canvas.resize(size, Image.Resampling.BICUBIC)
