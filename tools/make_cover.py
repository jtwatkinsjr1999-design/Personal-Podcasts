"""Proper Pack Daily cover from the official logo: 3000x3000 RGB JPEG.

Usage: python tools/make_cover.py shows/proper-pack-daily/cover.jpg <path to FinalizedProperPackLogo_Transparent.png>
The logo lives in OneDrive: Marketing/Branding/Logo/. Fonts: Anton + Fira Sans (Google Fonts).
"""
import sys
from PIL import Image, ImageDraw, ImageFont

S = 3000
NAVY = (36, 38, 91)
CYAN = (178, 247, 249)
WHITE = (255, 255, 255)
LOGO = sys.argv[2] if len(sys.argv) > 2 else "FinalizedProperPackLogo_Transparent.png"
ANTON = "/usr/share/fonts/truetype/google-fonts/ofl/anton/Anton-Regular.ttf"
FIRA = "/usr/share/fonts/truetype/google-fonts/ofl/firasans/FiraSans-SemiBold.ttf"

img = Image.new("RGB", (S, S), NAVY)

# Official logo, recolored to white through its own alpha channel.
logo = Image.open(LOGO).convert("RGBA")
logo = logo.crop(logo.getbbox())
alpha = logo.getchannel("A")
white = Image.new("RGBA", logo.size, WHITE + (255,))
white.putalpha(alpha)
lw = 1420
lh = round(logo.height * lw / logo.width)
white = white.resize((lw, lh), Image.LANCZOS)
# Optical centering: the mark is weighted left (tall P), so nudge right slightly.
lx, ly = (S - lw) // 2 + 50, 400
img.paste(white, (lx, ly), white)

d = ImageDraw.Draw(img)


def centered(text, font, y, fill, tracking=0):
    w = sum(font.getlength(ch) for ch in text) + tracking * (len(text) - 1)
    x = (S - w) / 2
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking


daily = ImageFont.truetype(ANTON, 470)
small = ImageFont.truetype(FIRA, 112)
# Place by measured ink box, not font line height.
top_off = daily.getbbox("DAILY")[1]
daily_top = ly + lh + 110
centered("DAILY", daily, daily_top - top_off, CYAN, tracking=60)
daily_bottom = daily_top + (daily.getbbox("DAILY")[3] - top_off)
centered("PACKAGING · MARKETS · WORLD · MILWAUKEE", small, daily_bottom + 120, WHITE, tracking=8)
print("daily bottom", daily_bottom)

out = sys.argv[1]
img.save(out, "JPEG", quality=88, optimize=True)
img.resize((300, 300), Image.LANCZOS).save(out.replace(".jpg", "_thumb.png"))
print("logo box", lx, ly, lw, lh)
