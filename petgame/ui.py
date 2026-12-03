"""Bộ vẽ giao diện kiểu bản gốc (gỗ, bo góc, chữ Fredoka): font, gradient, nút, thanh máu đá, icon."""
import pygame

from . import assets
from .config import ROOT

# ---------- font: Fredoka, thiếu glyph tiếng Việt thì dùng Baloo 2 ----------
_FILES = {
    ("f", False): "assets/fonts/Fredoka-SemiBold.ttf", ("f", True): "assets/fonts/Fredoka-Bold.ttf",
    ("b", False): "assets/fonts/Baloo2-SemiBold.ttf", ("b", True): "assets/fonts/Baloo2-Bold.ttf",
}
_FREDOKA_EXT = '\xa0¡¢£¤¥¦§¨©ª«¬®¯°±²³´µ¶·¸¹º»¼½¾¿ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖ×ØÙÚÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõö÷øùúûüýþÿıŁłŒœŠšŸŽžƒˆˇ˘˙˚˛˜˝ְֱֲֳִֵֶַָֹֺֻּ̧̨̀́̂̃̄̆̇̈̊̋̌־ׇֿׁׂאבגדהוזחטיךכלםמןנסעףפץצקרשת׳״–—‘’‚“”„†‡•…‰‹›⁄₪€'   # ký tự không phải ASCII mà Fredoka có glyph
_raw = {}
_fonts = {}
_text_cache = {}


def _load(kind, bold, size):
    k = (kind, bold, size)
    if k not in _raw:
        try:
            _raw[k] = pygame.font.Font(str(ROOT / _FILES[(kind, bold)]), size)
        except Exception as e:   # không có file font: dùng font mặc định
            print("[FONT]", e)
            _raw[k] = pygame.font.Font(None, int(size * 1.15))
    return _raw[k]


class Fnt:
    def __init__(self, size, bold):
        self.size = size
        self.main, self.alt = _load("f", bold, size), _load("b", bold, size)

    def pick(self, s):
        """Fredoka nếu có đủ glyph; thiếu (chữ Việt có dấu) thì dùng Baloo 2."""
        if all(ord(c) < 128 or c in _FREDOKA_EXT for c in s):
            return self.main
        return self.alt

    def render(self, s, color):
        key = (self.size, id(self.main), s, tuple(color))
        im = _text_cache.get(key)
        if im is None:
            if len(_text_cache) > 600:
                _text_cache.clear()
            im = self.pick(s).render(s, True, color)
            _text_cache[key] = im
        return im

    def width(self, s):
        return self.render(s, (0, 0, 0)).get_width()

    def height(self):
        return self.main.get_height()


def font(size, bold=True):
    k = (round(size), bold)
    if k not in _fonts:
        _fonts[k] = Fnt(round(size), bold)
    return _fonts[k]


def hexc(h, a=255):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a


def text(surf, s, f, color, pos, anchor="topleft", shadow=None, outline=None, ow=1):
    """Vẽ chữ; shadow=(màu, dy) đổ bóng xuống; outline=màu viền."""
    im = f.render(s, color)
    r = im.get_rect(**{anchor: pos})
    if outline:
        o = f.render(s, outline)
        for dx, dy in ((-ow, -ow), (ow, -ow), (-ow, ow), (ow, ow), (0, ow * 1.6)):
            surf.blit(o, (r.x + dx, r.y + dy))
    elif shadow:
        surf.blit(f.render(s, shadow[0]), (r.x, r.y + shadow[1]))
    surf.blit(im, r)
    return r


def wrap(s, f, width):
    out = []
    for para in s.split("\n"):
        line = ""
        for w in para.split(" "):
            t = (line + " " + w).strip()
            if line and f.width(t) > width:
                out.append(line)
                line = w
            else:
                line = t
        out.append(line)
    return out


# ---------- gradient / hình bo góc ----------
_grad_cache = {}


def grad(w, h, top, bot, r=0):
    w, h = max(1, int(w)), max(1, int(h))
    key = (w, h, tuple(top), tuple(bot), r)
    s = _grad_cache.get(key)
    if s is not None:
        return s
    if len(_grad_cache) > 300:
        _grad_cache.clear()
    strip = pygame.Surface((1, h), pygame.SRCALPHA)
    for y in range(h):
        t = y / max(1, h - 1)
        strip.set_at((0, y), tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,))
    s = pygame.transform.scale(strip, (w, h))
    if r > 0:
        mask = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), (0, 0, w, h), border_radius=int(r))
        s.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    _grad_cache[key] = s
    return s


def rrect(surf, rect, color, r=0, width=0):
    rect = pygame.Rect(rect)
    if len(color) == 4 and color[3] < 255 and not width:
        s = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(s, color, s.get_rect(), border_radius=int(r))
        surf.blit(s, rect.topleft)
    else:
        pygame.draw.rect(surf, color, rect, width, border_radius=int(r))


def box(surf, rect, top, bot, border=None, bw=2, r=6, hi=0):
    """Hộp gradient có viền tối; hi = vệt sáng mép trên."""
    rect = pygame.Rect(rect)
    if border:
        pygame.draw.rect(surf, border, rect, border_radius=int(r))
    inner = rect.inflate(-2 * bw, -2 * bw) if border else rect
    if inner.w <= 0 or inner.h <= 0:
        return inner
    surf.blit(grad(inner.w, inner.h, top, bot, max(0, r - bw)), inner.topleft)
    if hi:
        s = pygame.Surface((max(1, inner.w - 2 * int(r * .6)), max(1, int(hi))), pygame.SRCALPHA)
        s.fill((255, 255, 255, 70))
        surf.blit(s, (inner.x + int(r * .6), inner.y))
    return inner


def circle_grad(surf, c, r, inner, outer, border=None, bw=2, alpha=255):
    """Nút tròn gradient tâm lệch (35% 30%) như radial-gradient của bản gốc."""
    n = int(r * 2)
    key = ("c", n, tuple(inner), tuple(outer), tuple(border or ()), bw, alpha)
    s = _grad_cache.get(key)
    if s is None:
        s = pygame.Surface((n, n), pygame.SRCALPHA)
        cx, cy = n * .35, n * .30
        far = max(((cx), (n - cx))) * 1.25 + n * .2
        for i in range(24, 0, -1):
            t = i / 24
            col = tuple(int(inner[k] + (outer[k] - inner[k]) * t) for k in range(3)) + (alpha,)
            pygame.draw.circle(s, col, (int(cx + (n / 2 - cx) * t), int(cy + (n / 2 - cy) * t)), int(r * t))
        mask = pygame.Surface((n, n), pygame.SRCALPHA)
        pygame.draw.circle(mask, (255, 255, 255, 255), (n // 2, n // 2), int(r))
        s.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        if border:
            pygame.draw.circle(s, border, (n // 2, n // 2), int(r), bw)
        _grad_cache[key] = s
    surf.blit(s, (c[0] - r, c[1] - r))


def shadow(surf, rect, r=8, alpha=90, off=4, spread=3):
    rect = pygame.Rect(rect)
    s = pygame.Surface((rect.w + spread * 2, rect.h + spread * 2), pygame.SRCALPHA)
    pygame.draw.rect(s, (0, 0, 0, alpha), s.get_rect(), border_radius=int(r + spread))
    surf.blit(s, (rect.x - spread, rect.y - spread + off))


def shadow_circle(surf, c, r, alpha=40):
    s = pygame.Surface((r * 2 + 10, r * 2 + 10), pygame.SRCALPHA)
    pygame.draw.circle(s, (0, 0, 0, alpha // 2), (r + 5, r + 5), r + 3)
    pygame.draw.circle(s, (0, 0, 0, alpha), (r + 5, r + 5), r + 1)
    surf.blit(s, (c[0] - r - 5, c[1] - r - 5 + 3))


# ---------- icon (emoji dựng sẵn thành webp) ----------
def icon(name, h):
    im = assets.load_image("assets/ui/ic_%s.webp" % name)
    if im is None:
        return None
    return assets.scaled(im, im.get_width() * h / im.get_height(), h, False)


def icon_text(surf, ic, s, f, color, center, gap=4, shadow=None, ih=None):
    """Vẽ [icon] + chữ, căn giữa quanh `center`."""
    im = icon(ic, ih or f.size) if ic else None
    tw = f.width(s)
    total = tw + (im.get_width() + gap if im else 0)
    x = center[0] - total / 2
    if im:
        surf.blit(im, (x, center[1] - im.get_height() / 2))
        x += im.get_width() + gap
    text(surf, s, f, color, (x, center[1]), "midleft", shadow=shadow)


# ---------- nút ----------
def wood_icon_btn(surf, rect, ic, on=False):
    """Nút vuông gỗ góc trên phải (🐾 🗺️ ⚙️)."""
    rect = pygame.Rect(rect)
    shadow(surf, rect, 12, 110, 4, 4)
    box(surf, rect, hexc("#cf8a45") if on else hexc("#b8702f"), hexc("#8f5228") if on else hexc("#7a4420"), hexc("#2b160a"), 3, 12)
    pygame.draw.rect(surf, hexc("#ffd54a") if on else hexc("#d9a05a"), rect.inflate(-6, -6), 2, border_radius=9)
    im = icon(ic, round(rect.h * .5))
    if im:
        surf.blit(im, im.get_rect(center=rect.center))


def pill(surf, rect, top, bot, label, f, color=(255, 255, 255), dim=False, fill_alpha=None):
    rect = pygame.Rect(rect)
    r = rect.h // 2
    if fill_alpha is not None:
        rrect(surf, rect, top + (fill_alpha,), r)
    else:
        shadow(surf, rect, r, 100, 3, 3)
        surf.blit(grad(rect.w, rect.h, top, bot, r), rect.topleft)
    text(surf, label, f, color, rect.center, "center")
    if dim:
        veil = pygame.Surface(rect.size, pygame.SRCALPHA)
        pygame.draw.rect(veil, (0, 0, 0, 100), veil.get_rect(), border_radius=r)
        surf.blit(veil, rect.topleft)


# ---------- thanh máu khung đá ----------
BAR_COLS = {"pet": ["#1c6e2c", "#2f9e3f", "#55c84a", "#9be45a"],
            "enemy": ["#9b1c2c", "#cf3a2e", "#e8742a", "#f6a53a"]}


def stone_bar(surf, cx, y, w, frac, kind):
    w = max(8, int(w))
    h = max(4, round(w * .2))
    r = h * .3
    x0 = int(cx - w / 2)
    y = int(y)
    frac = max(0.0, min(1.0, frac))
    pygame.draw.rect(surf, hexc("#4a3322"), (x0 - 2, y - 2, w + 4, h + 4), border_radius=int(r + 2))
    pygame.draw.rect(surf, hexc("#80848b"), (x0, y, w, h), border_radius=int(r))
    pygame.draw.rect(surf, hexc("#2b2c31"), (x0, y, w, h), 1, border_radius=int(r))
    m = max(2, int(h * .22))
    ix, iy, iw, ih = x0 + m, y + m, w - 2 * m, h - 2 * m
    pygame.draw.rect(surf, hexc("#14141a"), (ix, iy, iw, ih), border_radius=max(1, int(r * .6)))
    fw = int(iw * frac)
    if fw > 0:
        cols = [hexc(c) for c in BAR_COLS[kind]]
        key = ("bar", kind, iw, ih)
        full = _grad_cache.get(key)
        if full is None:
            full = pygame.Surface((iw, ih), pygame.SRCALPHA)
            n = len(cols) - 1
            for x in range(iw):
                t = x / max(1, iw - 1) * n
                i = min(n - 1, int(t))
                u = t - i
                c = tuple(int(cols[i][k] + (cols[i + 1][k] - cols[i][k]) * u) for k in range(3))
                pygame.draw.line(full, c, (x, 0), (x, ih))
            sh = pygame.Surface((iw, ih), pygame.SRCALPHA)
            for yy in range(ih):
                t = yy / max(1, ih - 1)
                a = int(70 * (1 - t * 2)) if t < .5 else 0
                sh.fill((255, 255, 255, max(0, a)), (0, yy, iw, 1))
                if t > .5:
                    sh.fill((0, 0, 0, int(64 * (t - .5) * 2)), (0, yy, iw, 1))
            full.blit(sh, (0, 0))
            _grad_cache[key] = full
        surf.blit(full, (ix, iy), (0, 0, fw, ih))
