"""Charts as a PNG for the Telegram bot, drawn like the ones in the browser: same colours, same scales, gaps are hatched and never joined.
Needs Pillow (python3-pil, which Ubuntu Desktop already has). Without it the bot falls back to charts made of text."""
import io, math, os, time
try: from PIL import Image, ImageDraw, ImageFont
except ImportError: Image = None

TZ, W, L, R, S = 7 * 3600, 900, 92, 26, 2                  # width, left and right margins; drawn twice as large and then reduced, so lines are smooth
PAPER, PANEL, INK, DIM, RULE, HOT = "#191919", "#232323", "#F1EEE7", "#a9a69d", "#45443f", "#FF9100"
COLORS = ("#3987e5", "#199e70", "#9085e9", "#FF9100")
FONTS = [(f"/usr/share/fonts/truetype/{a}", f"/usr/share/fonts/truetype/{b}") for a, b in (("noto/NotoSans-Regular.ttf", "noto/NotoSans-Bold.ttf"), ("dejavu/DejaVuSans.ttf", "dejavu/DejaVuSans-Bold.ttf"), ("liberation/LiberationSans-Regular.ttf", "liberation/LiberationSans-Bold.ttf"))]      # all of them have every Vietnamese letter
def size(n, lang="vi", per=""):
    if n is None: return "–"
    for u, d in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if abs(n) >= d: s = f"{n / d:.1f}"; return (s.replace(".", ",") if lang == "vi" else s) + f" {u}{per}"
    return f"{n:.0f} B{per}"
def ready(): return Image is not None and any(all(map(os.path.exists, f)) for f in FONTS)
def _font(n, bold=False): return ImageFont.truetype(next(f[bold] for f in FONTS if all(map(os.path.exists, f))), n * S)
def ticks(top, unit):
    if unit == "%" and top >= 50: return [x for x in (0, 25, 50, 75, 100) if x <= top]
    k = 1000 ** int(math.log(max(top, 1), 1000)) if unit in ("B", "B/s", "tok") else 1; m = top / k; p = 10 ** math.floor(math.log10(m or 1)); s = next((x * p for x in (1, 2, 2.5, 5, 10) if m / (x * p) <= 4), p); return [i * s * k for i in range(int(m / s + 1e-9) + 1)]
def label(v, unit, lang="vi"):
    if unit in ("B", "B/s"): return size(v, lang, unit[1:]).replace(",0 ", " ").replace(".0 ", " ")
    if unit == "tok": return f"{v / 1e6:g}M" if v >= 1e6 else f"{v / 1e3:g}k" if v >= 1e3 else f"{v:g}"
    return f"{v:g} {unit}"
def _hatch(img, box):
    x0, y0, x1, y1 = map(int, box)
    if x1 - x0 < 2: return
    t = Image.new("RGB", (x1 - x0, y1 - y0), PAPER); d = ImageDraw.Draw(t); h = y1 - y0
    for x in range(-h, x1 - x0, 14): d.line((x, h, x + h, 0), fill=RULE, width=2)
    img.paste(t, (x0, y0))
def _mix(c, k, b=PAPER): a, b = (tuple(int(x[i:i + 2], 16) for i in (1, 3, 5)) for x in (c, b)); return tuple(round(p * k + q * (1 - k)) for p, q in zip(a, b))

def draw(title, sub, panels, lang="vi", h=230):
    """panels: [{title, note, unit, max, kind: "line"|"bar", start, end, series: [{label, step, rows: [[t, avg, min, max]]}]}]
    or kind "bar" with bars: [(label under the bar, [one value per series])] and names. -> PNG bytes"""
    H = 92 + len(panels) * h + 10; img = Image.new("RGB", (W * S, H * S), PAPER); d = ImageDraw.Draw(img); big, mid, tiny = _font(25, True), _font(17, True), _font(14); s = S
    def text(x, y, t, f, c=INK, a="la"): d.text((x * s, y * s), t, font=f, fill=c, anchor=a)
    d.polygon([(28 * s, 24 * s), (40 * s, 31 * s), (28 * s, 38 * s), (16 * s, 31 * s)], fill=INK); d.polygon([(16 * s, 34 * s), (27 * s, 40.4 * s), (27 * s, 52 * s), (16 * s, 45.6 * s)], fill="#8b8982"); d.polygon([(40 * s, 34 * s), (29 * s, 40.4 * s), (29 * s, 52 * s), (40 * s, 45.6 * s)], fill=HOT)
    text(54, 22, title, big); text(54, 52, sub, tiny, DIM); none = {"vi": "Chưa có số đo trong khoảng này", "en": "No measurements in this range"}[lang]
    for n, p in enumerate(panels):
        y0 = 88 + n * h; top, bot, rt = y0 + 42, y0 + h - 34, W - R; d.line((16 * s, y0 * s, (W - 16) * s, y0 * s), fill=RULE, width=s); text(16, y0 + 12, p["title"], mid); x = W - 16; bars = p.get("kind") == "bar"
        if p.get("note"): text(x, y0 + 14, p["note"], tiny, DIM, "ra"); x -= d.textlength(p["note"], font=tiny) / s + 22
        names = p["names"] if bars else [q["label"] for q in p["series"]]
        if len(names) > 1:
            for i, name in reversed(list(enumerate(names))): x -= d.textlength(name, font=tiny) / s; text(x, y0 + 14, name, tiny, DIM); d.rectangle(((x - 16) * s, (y0 + 18) * s, (x - 6) * s, (y0 + 27) * s), fill=COLORS[i % 4]); x -= 34
        vals = [v for _, v in p["bars"]] if bars else []; rows = [] if bars else [r for q in p["series"] for r in q["rows"] if r[1] is not None]
        if not (vals or rows): text(W / 2, (top + bot) / 2, none, tiny, DIM, "mm"); continue
        peak = max((sum(v) for v in vals), default=0) if bars else max(r[3 if len(p["series"]) == 1 else 1] for r in rows); hi = p.get("max") or peak * 1.12 or 1; Y = lambda v: (bot - min(v, hi) / hi * (bot - top)) * s
        if not bars:
            a, b = p["start"], p["end"]; X = lambda t: (L + (min(max(t, a), b) - a) / (b - a) * (rt - L)) * s; step = max(q.get("step") or 60 for q in p["series"]); seen = sorted({int(r[0] // step) for r in rows}); edge = [int(a // step) - 1, *seen, int(b // step) + 1]
            for i, j in zip(edge, edge[1:]):
                if j - i > 2: _hatch(img, (X((i + 1) * step), top * s, X(j * step), bot * s))
        for v in ticks(hi, p["unit"]):
            d.line((L * s, Y(v), rt * s, Y(v)), fill=RULE, width=s if v else 2 * s); text(L - 10, Y(v) / s, label(v, p["unit"], lang), tiny, DIM, "rm")
        if bars:
            w = (rt - L) / len(vals); skip = max(1, math.ceil(len(vals) / 12))
            for i, (name, v) in enumerate(p["bars"]):
                x, base = L + i * w, 0
                for k, q in enumerate(v):
                    if q > 0: d.rectangle(((x + w * .14) * s, Y(base + q), (x + w * .86) * s, Y(base)), fill=COLORS[k % 4])
                    base += q
                if (len(vals) - 1 - i) % skip == 0: text(x + w / 2, bot + 9, name, tiny, DIM, "ma")
            continue
        for k, q in enumerate(p["series"]):
            c = COLORS[k % 4]; st = q.get("step") or step; part, parts = [], []
            for r in q["rows"]:
                if r[1] is None or part and r[0] - part[-1][0] > st * 1.5: parts.append(part); part = []
                if r[1] is not None: part.append(r)
            for g in [x for x in [*parts, part] if x]:
                P = lambda i: [(X(r[0] + st / 2), Y(r[i])) for r in g]
                if len(g) == 1: x, y = P(1)[0]; d.ellipse((x - 2 * s, y - 2 * s, x + 2 * s, y + 2 * s), fill=c); continue
                if len(p["series"]) == 1: d.polygon(P(3) + P(2)[::-1], fill=_mix(c, .28))
                d.line(P(1), fill=c, width=round(2.2 * s), joint="curve")
        for i in range(6):
            t = a + (b - a) * i / 5; text(L + (rt - L) * i / 5, bot + 9, time.strftime("%-d/%-m" if b - a > 3 * 86400 else "%H:%M", time.gmtime(t + TZ)), tiny, DIM, "la" if i == 0 else "ra" if i == 5 else "ma")
    out = io.BytesIO(); img.resize((W, H), Image.LANCZOS).save(out, "PNG", optimize=True); return out.getvalue()
