"""Draws assets/christmas.gif and assets/new-year.gif. Needs Pillow; the bot itself does not."""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent.parent / "assets"
W, H, FRAMES = 640, 400, 40


def font(size):
    return ImageFont.load_default(size=size)


def text(draw, y, words, size, fill, stroke):
    draw.text((W / 2, y), words, font=font(size), fill=fill, anchor="mm", stroke_width=4, stroke_fill=stroke)


def sky(top, bottom):
    image = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(image)
    for y in range(H):
        t = y / H
        draw.line([(0, y), (W, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return image


def glass(draw, x, y, s, whiskey=(214, 132, 38)):
    """A tasting glass with a pour in it. (x, y) is the middle of the base."""
    draw.polygon([(x - 9 * s, y), (x + 9 * s, y), (x + 4 * s, y - 6 * s), (x - 4 * s, y - 6 * s)], fill=(205, 222, 235))
    draw.ellipse([x - 12 * s, y - 28 * s, x + 12 * s, y - 5 * s], fill=whiskey, outline=(225, 238, 248), width=2)
    draw.polygon([(x - 11 * s, y - 19 * s), (x + 11 * s, y - 19 * s), (x + 7 * s, y - 40 * s), (x - 7 * s, y - 40 * s)],
                 fill=(92, 104, 128), outline=(225, 238, 248))


def save(frames, name):
    path = ASSETS / name
    small = [f.quantize(colors=96, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
    small[0].save(path, save_all=True, append_images=small[1:], duration=80, loop=0, optimize=True)
    print(path, path.stat().st_size)


def christmas():
    rng = random.Random(25)
    base = sky((10, 18, 52), (44, 62, 112))
    draw = ImageDraw.Draw(base)
    draw.ellipse([-120, 330, W + 120, 520], fill=(236, 243, 252))
    draw.rectangle([302, 318, 338, 350], fill=(96, 60, 34))
    tiers = [(92, 176, 58), (138, 236, 92), (192, 324, 130)]
    for top, bottom, half in tiers:
        draw.polygon([(320, top), (320 - half, bottom), (320 + half, bottom)], fill=(22, 104, 58), outline=(16, 78, 44))
    for x, color, ribbon in [(196, (190, 30, 45), (250, 210, 90)), (412, (38, 92, 170), (245, 245, 245)), (460, (120, 44, 140), (250, 210, 90))]:
        draw.rectangle([x, 326, x + 38, 362], fill=color)
        draw.rectangle([x + 16, 326, x + 22, 362], fill=ribbon)
        draw.ellipse([x + 7, 316, x + 19, 328], outline=ribbon, width=3)
        draw.ellipse([x + 19, 316, x + 31, 328], outline=ribbon, width=3)
    glass(draw, 120, 372, 1.7)
    glass(draw, 540, 372, 1.7)
    lights = []
    for top, bottom, half in tiers:
        for row in (0.55, 0.93):
            reach, y = half * row * 0.86, top + (bottom - top) * row
            count = max(3, int(reach // 13))
            lights += [(320 - reach + 2 * reach * i / (count - 1), y + 5 * math.sin(math.pi * i / (count - 1))) for i in range(count)]
    colors = [(255, 70, 70), (255, 205, 70), (90, 190, 255), (120, 240, 120), (255, 130, 220)]
    flakes = [(rng.random() * W, rng.random() * H, rng.choice([1, 2, 2, 3]), rng.choice([1, 2])) for _ in range(90)]
    frames = []
    for f in range(FRAMES):
        image = base.copy()
        draw = ImageDraw.Draw(image)
        for i, (x, y) in enumerate(lights):
            on = (f // 5 + i) % 3 != 0
            color = colors[i % 5] if on else tuple(c // 3 for c in colors[i % 5])
            r = 5 if on else 4
            draw.ellipse([x - r, y - r, x + r, y + r], fill=color)
        r = 20 + 4 * math.sin(2 * math.pi * f / 20)
        star = [(320 + (r if k % 2 == 0 else r * .42) * math.sin(k * math.pi / 5), 90 - (r if k % 2 == 0 else r * .42) * math.cos(k * math.pi / 5)) for k in range(10)]
        draw.polygon(star, fill=(255, 224, 96))
        for x, y, size, laps in flakes:
            yy = (y + laps * H * f / FRAMES) % H
            xx = x + 7 * math.sin(2 * math.pi * f / FRAMES + x)
            draw.ellipse([xx - size, yy - size, xx + size, yy + size], fill=(250, 252, 255))
        text(draw, 36, "MERRY CHRISTMAS", 46, (255, 226, 120), (150, 20, 34))
        frames.append(image)
    save(frames, "christmas.gif")


def new_year():
    rng = random.Random(31)
    base = sky((5, 6, 24), (30, 22, 66))
    draw = ImageDraw.Draw(base)
    for _ in range(70):
        x, y = rng.randrange(W), rng.randrange(250)
        draw.point((x, y), fill=(170, 175, 210))
    x = 0
    while x < W:
        w, h = rng.randrange(28, 56), rng.randrange(36, 108)
        draw.rectangle([x, H - h, x + w, H], fill=(12, 12, 28))
        for wx in range(x + 6, x + w - 5, 10):
            for wy in range(H - h + 8, H - 4, 13):
                if rng.random() < .45:
                    draw.rectangle([wx, wy, wx + 3, wy + 5], fill=(236, 190, 92))
        x += w + 2
    palette = [(255, 92, 92), (255, 208, 84), (96, 200, 255), (150, 255, 150), (255, 140, 230), (255, 255, 255)]
    bursts = []
    for i in range(11):
        bursts.append((60 + (i * 197) % 530, rng.randrange(60, 215), round(i * FRAMES / 11), palette[i % 6], palette[(i + 2) % 6],
                       rng.randrange(62, 105), rng.choice([18, 22, 26])))
    frames = []
    for f in range(FRAMES):
        image = base.copy()
        draw = ImageDraw.Draw(image)
        for bx, by, start, color, second, radius, rays in bursts:
            age = (f - start) % FRAMES
            if age < 6:  # the rocket going up
                y = H - 60 - (H - 60 - by) * age / 6
                draw.line([(bx, y), (bx, y + 20)], fill=(255, 220, 160), width=3)
            elif age < 25:
                t = (age - 6) / 19
                reach, fade = radius * (1 - (1 - t) ** 3), 1 - t ** 2
                for ring, tint in ((1, color), (.58, second)):
                    shade = tuple(round(c * fade + b * (1 - fade)) for c, b in zip(tint, (16, 13, 42)))
                    for k in range(rays):
                        a = 2 * math.pi * k / rays
                        dx, dy, drop = math.cos(a) * ring, math.sin(a) * ring, 26 * t * t
                        inner = reach * max(.0, t * .75)
                        draw.line([(bx + dx * inner, by + dy * inner + drop), (bx + dx * reach, by + dy * reach + drop)], fill=shade, width=2)
                        ex, ey = bx + dx * reach, by + dy * reach + drop
                        draw.ellipse([ex - 2, ey - 2, ex + 2, ey + 2], fill=shade)
        glass(draw, 270, 384, 2.1)
        glass(draw, 370, 384, 2.1)
        text(draw, 262, "HAPPY NEW YEAR", 54, (255, 226, 120), (70, 24, 96))
        frames.append(image)
    save(frames, "new-year.gif")


christmas()
new_year()
