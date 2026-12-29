"""Generate a consistent family of smooth, 3D-style weather icon PNGs.

Run:  python icons/generate_icons.py
Produces 256x256 RGBA PNGs in this folder: sun, moon, partly_cloudy_day,
partly_cloudy_night, cloudy, fog, rain, snow, storm.
"""
import math
import os

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE = 256


def new_img():
    return Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))


def radial_sphere(size, cx, cy, r, light, dark, highlight=255):
    """Draw a shaded sphere with an off-center specular highlight."""
    img = new_img()
    d = ImageDraw.Draw(img)
    steps = max(8, r // 2)
    for i in range(steps, 0, -1):
        t = i / steps
        rr = int(r * t)
        # blend light->dark by distance from center
        col = tuple(int(light[c] + (dark[c] - light[c]) * (1 - t)) for c in range(3))
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=col + (255,))
    # specular highlight
    hl = Image.new("L", (SIZE, SIZE), 0)
    hd = ImageDraw.Draw(hl)
    hx, hy, hr = cx - r * 0.35, cy - r * 0.4, r * 0.42
    hd.ellipse([hx - hr, hy - hr * 0.7, hx + hr, hy + hr * 0.7], fill=highlight)
    hl = hl.filter(ImageFilter.GaussianBlur(r * 0.18))
    white = Image.new("RGBA", (SIZE, SIZE), (255, 255, 255, 0))
    white.putalpha(hl)
    img = Image.alpha_composite(img, white)
    return img


def draw_sun_rays(img, cx, cy, r):
    d = ImageDraw.Draw(img)
    for k in range(8):
        a = math.radians(k * 45)
        x1 = cx + math.cos(a) * (r * 1.25)
        y1 = cy + math.sin(a) * (r * 1.25)
        x2 = cx + math.cos(a) * (r * 1.75)
        y2 = cy + math.sin(a) * (r * 1.75)
        d.line([x1, y1, x2, y2], fill=(255, 193, 7, 255), width=10)
    return img


def cloud(img, cx, cy, scale=1.0, top=(245, 248, 252), bottom=(176, 190, 210),
          shadow=None):
    """Fluffy 3D-shaded cloud centered at (cx, cy)."""
    s = scale
    # soft drop shadow underneath
    sh = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sy = int(cy + 46 * s)
    sd.ellipse([cx - 70 * s, sy - 12 * s, cx + 70 * s, sy + 12 * s],
               fill=(20, 30, 50, 70))
    sh = sh.filter(ImageFilter.GaussianBlur(6))
    img = Image.alpha_composite(img, sh)

    d = ImageDraw.Draw(img)
    # base slab + puffs, shaded top-to-bottom via stacked ellipses
    puffs = [(-48, 8, 30), (-16, -12, 40), (22, -6, 34), (52, 10, 26)]
    for dx, dy, r in puffs:
        rr = r * s
        px, py = cx + dx * s, cy + dy * s
        # vertical gradient by drawing shrinking lighter ellipses on top
        for i in range(6):
            t = i / 5
            col = tuple(int(bottom[c] + (top[c] - bottom[c]) * t) for c in range(3))
            rad = rr * (1 - 0.12 * (1 - t))
            oy = -rr * 0.18 * (1 - t)
            d.ellipse([px - rad, py - rad + oy, px + rad, py + rad + oy],
                      fill=col + (255,))
    # bottom slab to flatten the base
    bx1, by1 = cx - 74 * s, cy + 6 * s
    bx2, by2 = cx + 74 * s, cy + 38 * s
    d.rounded_rectangle([bx1, by1, bx2, by2], radius=(by2 - by1) // 2,
                        fill=bottom + (255,))
    # subtle top rim light
    rim = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.arc([cx - 40 * s, cy - 46 * s, cx + 40 * s, cy + 6 * s], 200, 340,
           fill=(255, 255, 255, 160), width=4)
    rim = rim.filter(ImageFilter.GaussianBlur(1.5))
    return Image.alpha_composite(img, rim)


def crescent_moon():
    """Shaded sphere with an offset circle carved out to form a crescent."""
    img = radial_sphere(SIZE, 128, 128, 78, (250, 244, 214), (196, 178, 128))
    carve = Image.new("L", (SIZE, SIZE), 255)
    cdrv = ImageDraw.Draw(carve)
    cdrv.ellipse([116, 40, 240, 164], fill=0)   # hole stays transparent
    img.putalpha(Image.composite(img.getchannel("A"),
                                 Image.new("L", (SIZE, SIZE), 0), carve))
    return img


def droplets(img, color=(90, 160, 240)):
    d = ImageDraw.Draw(img)
    for x, y in [(88, 196), (128, 206), (168, 196)]:
        d.polygon([(x, y - 16), (x - 8, y + 4), (x + 8, y + 4)], fill=color + (255,))
        d.ellipse([x - 8, y - 2, x + 8, y + 14], fill=color + (255,))
    return img


def snowflakes(img):
    d = ImageDraw.Draw(img)
    for x, y in [(92, 198), (130, 208), (168, 198)]:
        for k in range(3):
            a = math.radians(k * 60)
            d.line([x - math.cos(a) * 9, y - math.sin(a) * 9,
                    x + math.cos(a) * 9, y + math.sin(a) * 9],
                   fill=(200, 225, 250, 255), width=4)
    return img


def bolt(img):
    d = ImageDraw.Draw(img)
    pts = [(136, 168), (112, 216), (130, 216), (118, 252), (156, 204),
           (138, 204), (152, 168)]
    d.polygon(pts, fill=(255, 214, 64, 255))
    return img


def save(img, name):
    path = os.path.join(HERE, name + ".png")
    img.save(path, "PNG")
    print("wrote", path)


def main():
    # sun
    sun = radial_sphere(SIZE, 128, 128, 62, (255, 236, 130), (240, 160, 30))
    sun = draw_sun_rays(sun, 128, 128, 62)
    save(sun, "sun")

    # moon
    save(crescent_moon(), "moon")

    # partly cloudy day: small sun + cloud in front
    pcd = radial_sphere(SIZE, 168, 84, 42, (255, 236, 130), (240, 160, 30))
    pcd = draw_sun_rays(pcd, 168, 84, 42)
    pcd = cloud(pcd, 118, 150, 0.95)
    save(pcd, "partly_cloudy_day")

    # partly cloudy night: crescent + cloud
    moon_small = crescent_moon().resize((150, 150))
    base = new_img()
    base.paste(moon_small, (110, 20), moon_small)
    pcn = Image.alpha_composite(base, cloud(new_img(), 118, 150, 0.95))
    save(pcn, "partly_cloudy_night")

    # cloudy: two overlapping clouds
    cld = cloud(new_img(), 168, 108, 0.7)
    cld = Image.alpha_composite(cld, cloud(new_img(), 112, 150, 0.9))
    save(cld, "cloudy")

    # fog: cloud + horizontal haze lines
    fog = cloud(new_img(), 128, 104, 0.85)
    d = ImageDraw.Draw(fog)
    for i, y in enumerate([176, 198, 220]):
        x1 = 60 + (i % 2) * 14
        d.line([x1, y, x1 + 136, y], fill=(170, 185, 205, 230), width=9)
    save(fog, "fog")

    # rain
    rain = cloud(new_img(), 128, 104, 0.9)
    rain = droplets(rain)
    save(rain, "rain")

    # snow
    snowimg = cloud(new_img(), 128, 104, 0.9)
    snowimg = snowflakes(snowimg)
    save(snowimg, "snow")

    # storm: dark cloud + bolt
    dark_top, dark_bottom = (120, 130, 150), (70, 80, 100)
    st = new_img()
    st = cloud(st, 128, 96, 0.9, top=dark_top, bottom=dark_bottom)
    st = bolt(st)
    save(st, "storm")


if __name__ == "__main__":
    main()