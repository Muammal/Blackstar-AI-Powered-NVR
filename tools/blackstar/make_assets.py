"""Generate Black Star brand assets for the NVR web UI and backend.

Usage: python make_assets.py <source-logo.png> <repo-root>
"""
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SRC = Path(sys.argv[1])
ROOT = Path(sys.argv[2])
BRAND = ROOT / "web/images/branding"
PUBLIC = ROOT / "web/public/images"
SS = 8  # supersampling factor for anti-aliased rings


def ring(size, radius_frac, stroke_frac, bg=(0, 0, 0, 255), fg=(255, 255, 255, 255)):
    """Square icon: white ring centred on a background (bg=None -> transparent)."""
    n = size * SS
    img = Image.new("RGBA", (n, n), bg if bg else (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = radius_frac * n
    w = max(stroke_frac * n, 1.2 * SS)  # never thinner than ~1.2px at final size
    c = n / 2
    d.ellipse([c - r, c - r, c + r, c + r], outline=fg, width=round(w))
    return img.resize((size, size), Image.LANCZOS)


def stroke_for(size):
    # The brand ring is hairline-thin; thicken it at small sizes so it stays visible.
    if size <= 32:
        return 0.10
    if size <= 96:
        return 0.075
    return 0.05


# ---- wordmark cut from the supplied logo (white glyphs -> alpha) ----
logo = Image.open(SRC).convert("L")
bbox = ImageChops.difference(logo, Image.new("L", logo.size, 0)).point(lambda p: 255 if p > 40 else 0).getbbox()
pad = int(0.02 * logo.width)
crop = logo.crop((max(bbox[0] - pad, 0), max(bbox[1] - pad, 0),
                  min(bbox[2] + pad, logo.width), min(bbox[3] + pad, logo.height)))

wordmark = Image.new("RGBA", crop.size, (255, 255, 255, 0))
wordmark.putalpha(crop)
h = 256
wordmark = wordmark.resize((round(crop.width * h / crop.height), h), Image.LANCZOS)
wordmark.save(BRAND / "blackstar-wordmark.png", optimize=True)

# Birdseye background logo: luminance-as-alpha LA image, ~400px wide
bw = 400
be = crop.resize((bw, round(crop.height * bw / crop.width)), Image.LANCZOS)
birdseye = Image.merge("LA", (Image.new("L", be.size, 255), be))
birdseye.save(ROOT / "frigate/images/birdseye.png", optimize=True)

# ---- browser / PWA icons: white ring on black ----
def save_ring(path, size, radius=0.36, bg=(0, 0, 0, 255), mode="RGBA"):
    im = ring(size, radius, stroke_for(size), bg=bg)
    if mode != "RGBA":
        im = im.convert(mode)
    im.save(path, optimize=True)


save_ring(BRAND / "favicon-16x16.png", 16, radius=0.40)
save_ring(BRAND / "favicon-32x32.png", 32, radius=0.40)
save_ring(BRAND / "favicon.png", 512)
save_ring(BRAND / "apple-touch-icon.png", 180, mode="RGB")
save_ring(BRAND / "mstile-150x150.png", 270)
save_ring(PUBLIC / "apple-touch-icon.png", 180, mode="RGB")
save_ring(PUBLIC / "android-chrome-192x192.png", 192)
save_ring(PUBLIC / "android-chrome-512x512.png", 512)
# maskable: keep the ring inside the 80% safe zone
save_ring(PUBLIC / "maskable-icon.png", 180, radius=0.28)
# notification badge: Android uses only the alpha mask -> ring on transparent
ring(96, 0.36, 0.09, bg=None).save(PUBLIC / "maskable-badge.png", optimize=True)

ico = [ring(s, 0.40, stroke_for(s)) for s in (16, 32, 48)]
ico[2].save(BRAND / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], append_images=ico[:2])

(BRAND / "favicon.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
    '<rect width="512" height="512" rx="96" fill="#000"/>'
    '<circle cx="256" cy="256" r="176" fill="none" stroke="#fff" stroke-width="28"/>'
    "</svg>\n",
    encoding="utf-8",
)

old_license = BRAND / "LICENSE"
if old_license.exists():
    old_license.unlink()

print("wordmark", wordmark.size, "birdseye", birdseye.size)
