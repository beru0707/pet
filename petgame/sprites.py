"""Hoạt ảnh + vẽ nhân vật (thú, quái) với phép tính neo/lật giống bản JS."""
import math

import pygame
from . import assets
from .config import PET_DEF, PET_ANIM, ENEMY_TYPES, PET_BASE_SIZE


class Actor:
    """Một nhân vật có thể vẽ: định nghĩa (def), bảng hoạt ảnh, và trạng thái hoạt ảnh."""

    def __init__(self, name, kind="pet"):
        self.kind, self.name = kind, name
        if kind == "pet":
            self.d = next(d for d in PET_DEF if d["name"] == name)
            self.specs = PET_ANIM[name]
            self.aspect = self.d["sw"] / self.d["sh"]
            self.h = PET_BASE_SIZE * self.d["scale"]
            self.ax = 0.5 - self.d["ox"] / self.aspect
            self.anchor = 1 - self.d["oy"]
            self.sprite_left = self.d["spriteLeft"]
        else:
            t = ENEMY_TYPES[name]
            self.d, self.specs = t, t["sheets"]
            d0 = t
            self.h, self.ax, self.anchor = t["h"], t["ax"], t["anchor"]
            self.aspect = None
            self.sprite_left = t["spriteLeft"]
        self.x = self.y = 0.0
        self.face_left = False
        self.state, self.t = "idle", 0.0

    def set_state(self, s, restart=False):
        if s != self.state or restart:
            self.state, self.t = s, 0.0

    def spec(self, state=None):
        return self.specs.get(state or self.state) or self.specs.get("idle")

    def frames(self, state=None):
        sp = self.spec(state)
        return assets.load_sheet(sp) if sp else None

    def frame_index(self, loop=True):
        sp, fr = self.spec(), self.frames()
        if not fr:
            return 0
        i = int(self.t * sp.get("fps", 12))
        return i % len(fr) if loop else min(i, len(fr) - 1)

    def finished(self):
        fr = self.frames()
        sp = self.spec()
        return bool(fr) and self.t * sp.get("fps", 12) >= len(fr)

    def draw(self, surf, S, ox, oy, loop=True, alpha=255, tint=None, glow=False):
        fr = self.frames()
        if not fr:
            return
        sp = self.spec()
        im = fr[self.frame_index(loop)]
        fw, fh = im.get_size()
        h = self.h * sp.get("scale", 1)
        w = h * fw / fh
        flip = self.face_left != self.sprite_left
        axf = (1 - self.ax) if flip else self.ax
        dx = sp.get("dx", 0) * h * (-1 if self.face_left else 1)
        left = self.x + dx - w * axf
        top = self.y + sp.get("dy", 0) * h - h * self.anchor
        spr = assets.scaled(im, w * S, h * S, flip)
        if glow:   # pet được chọn: quầng sáng vàng bao quanh hình
            m = pygame.mask.from_surface(spr, 40).to_surface(setcolor=(255, 214, 60, 255), unsetcolor=(0, 0, 0, 0))
            sx, sy = ox + left * S, oy + top * S
            pad = 8
            g = pygame.Surface((spr.get_width() + pad * 2, spr.get_height() + pad * 2), pygame.SRCALPHA)
            for r, a in ((7, 38), (5, 55), (3, 85)):
                m2 = m.copy(); m2.set_alpha(a)
                for i in range(12):
                    ang = i * math.pi / 6
                    g.blit(m2, (pad + math.cos(ang) * r, pad + math.sin(ang) * r))
            surf.blit(g, (sx - pad, sy - pad))
        if alpha < 255 or tint:
            spr = spr.copy()
            if tint:
                spr.fill(tint, special_flags=pygame.BLEND_RGB_ADD)
            spr.set_alpha(alpha)
        surf.blit(spr, (ox + left * S, oy + top * S))
