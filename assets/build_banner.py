"""Generate banner-light.svg / banner-dark.svg.

Same structure as the profile/multi-drone banners: 480 dots morph
cloud -> 3D line model -> cloud over 6s (SMIL animate on path d).
The model here is a bus at a stop: bus body, windows, wheels, shelter,
stop sign, and three waiting people.
"""

import math
import random
from pathlib import Path

random.seed(42)
N = 480
CX, CY, SCALE = 965, 200, 95
PITCH = math.radians(24)

SEGMENTS: list[tuple[tuple, tuple]] = []


def seg(a, b):
    SEGMENTS.append((a, b))


def box(x0, y0, z0, x1, y1, z1):
    corners = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    for i, a in enumerate(corners):
        for b in corners[i + 1:]:
            if sum(1 for u, v in zip(a, b) if u != v) == 1:
                seg(a, b)


def circle(cx, cy, cz, r, plane="xy", n=20):
    pts = []
    for i in range(n + 1):
        t = 2 * math.pi * i / n
        if plane == "xy":
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t), cz))
        else:
            pts.append((cx + r * math.cos(t), cy, cz + r * math.sin(t)))
    for a, b in zip(pts, pts[1:]):
        seg(a, b)


# Bus: body, window band, door, wheels (x right, y up, z depth)
box(-1.9, -0.55, -0.45, 0.7, 0.75, 0.45)
box(-1.9, 0.25, -0.46, 0.7, 0.68, 0.46)
for x in (-1.35, -0.8, -0.25, 0.3):
    seg((x, 0.25, 0.46), (x, 0.68, 0.46))
seg((0.45, -0.55, 0.46), (0.45, 0.25, 0.46))
circle(-1.25, -0.72, 0.45, 0.3)
circle(0.15, -0.72, 0.45, 0.3)
circle(-1.25, -0.72, 0.45, 0.13)
circle(0.15, -0.72, 0.45, 0.13)
# Shelter: roof + posts + bench, right of the bus
box(1.05, 0.85, -0.5, 2.15, 0.95, 0.5)
for x in (1.1, 2.1):
    for z in (-0.45, 0.45):
        seg((x, -0.95, z), (x, 0.85, z))
seg((1.1, -0.35, 0.3), (2.1, -0.35, 0.3))
seg((1.1, -0.35, -0.1), (2.1, -0.35, -0.1))
# Stop sign pole
seg((2.45, -0.95, 0), (2.45, 1.15, 0))
box(2.28, 0.72, -0.03, 2.62, 1.15, 0.03)
# Waiting people under the shelter
for x, h in ((1.35, 0.95), (1.7, 1.05), (2.0, 0.9)):
    circle(x, -0.95 + h, 0.1, 0.11)
    seg((x, -0.95 + h - 0.11, 0.1), (x, -0.95, 0.1))
    seg((x - 0.16, -0.95 + h - 0.45, 0.1), (x + 0.16, -0.95 + h - 0.45, 0.1))
# Ground line
seg((-2.2, -1.02, 0.5), (2.7, -1.02, 0.5))
seg((-2.2, -1.02, -0.5), (2.7, -1.02, -0.5))


def sample_points() -> list[tuple[float, float, float]]:
    lengths = [math.dist(a, b) for a, b in SEGMENTS]
    total = sum(lengths)
    pts = []
    for (a, b), length in zip(SEGMENTS, lengths):
        count = max(1, round(N * length / total))
        for i in range(count):
            t = i / count
            pts.append(tuple(a[k] + (b[k] - a[k]) * t for k in range(3)))
    random.shuffle(pts)
    return (pts * (N // len(pts) + 1))[:N]


def project(p, yaw):
    x, y, z = p
    x, z = x * math.cos(yaw) - z * math.sin(yaw), x * math.sin(yaw) + z * math.cos(yaw)
    y, z = y * math.cos(PITCH) - z * math.sin(PITCH), y * math.sin(PITCH) + z * math.cos(PITCH)
    return CX + x * SCALE, CY - y * SCALE


def frame_d(points):
    return "".join(f"M{round(x)} {round(y)}h0" for x, y in points)


def build(theme: str) -> str:
    model = sample_points()
    cloud = [
        (CX + random.gauss(0, 150), CY + random.gauss(0, 85)) for _ in range(N)
    ]
    frames = []
    steps = 20
    for i in range(steps):
        t = i / (steps - 1)  # 0 cloud -> 0.5 model -> 1 cloud
        morph = math.sin(math.pi * t) ** 1.5
        yaw = math.radians(-14 + 28 * t)
        pts = []
        for (cx, cy), p in zip(cloud, model):
            mx, my = project(p, yaw)
            pts.append((cx + (mx - cx) * morph, cy + (my - cy) * morph))
        frames.append(frame_d(pts))
    if theme == "light":
        bg, border, title, sub = "#f6f8fa", "#d1d9e0", "#1f2328", "#59636e"
    else:
        bg, border, title, sub = "#0d1117", "#30363d", "#f0f6fc", "#9198a1"
    values = ";".join(frames)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="400" viewBox="0 0 1280 400" font-family="-apple-system,'Segoe UI',Helvetica,Arial,sans-serif" role="img" aria-label="Stopcast">
<rect x=".5" y=".5" width="1279" height="399" rx="24" fill="{bg}" stroke="{border}"/>
<path fill="none" stroke="#2f81f7" stroke-width="4.4" stroke-linecap="round" d="{frames[0]}">
<animate attributeName="d" values="{values}" dur="6s" repeatCount="indefinite"/>
</path>
<text x="70" y="150" font-size="64" font-weight="700" fill="{title}">Stopcast</text>
<text x="72" y="205" font-size="21" fill="{sub}">Bus stop congestion, estimated from public data</text>
<text x="72" y="245" font-size="17" font-family="monospace" fill="{sub}">Little's Law · OA-12913 · load_dataset()</text>
</svg>
'''


if __name__ == "__main__":
    here = Path(__file__).parent
    for theme in ("light", "dark"):
        (here / f"banner-{theme}.svg").write_text(build(theme), encoding="utf-8")
        print(theme, (here / f"banner-{theme}.svg").stat().st_size)
