"""Vòng lặp game.

Chế độ: free (thả thú; có thêm xem toàn cảnh), pick (chọn đội), prep (chuẩn bị: kéo thẻ vào map),
fight (đánh theo đợt), result (tổng kết).
"""
import math
import random

import pygame

try:
    import unicodedata
except ImportError:   # một số bản Python cho web không có
    unicodedata = None

from . import assets, save, tilemap as tm
from .config import (CW, CH, MAPS, PET_DEF, BATTLE_CFG, LEVEL_CFG, PET_BATTLE, PET_BATTLE_DEFAULT,
                     KEY_SPEED_WALK, SELECTED_SPEED_MUL, ENEMY_TYPES, map_by_id, pet_exp_need)
from .sprites import Actor
from .touch import Touch

WIN = (1280, 640)
BAR_H = 44
CARD_BAR_H = 116
WORLD_VIEW = (WIN[0], WIN[1] - BAR_H)
S = min(WORLD_VIEW[0] / CW, WORLD_VIEW[1] / CH)
OX = (WORLD_VIEW[0] - CW * S) / 2
OY = BAR_H + (WORLD_VIEW[1] - CH * S) / 2
VIEW_RECT = pygame.Rect(round(OX), round(OY), round(CW * S), round(CH * S))
X0, X1, Y0, Y1 = 90, CW - 90, 170, 960
GRAV, JUMP_V = 2600.0, 900.0
RUN_SPEED = KEY_SPEED_WALK * SELECTED_SPEED_MUL * 2.2     # pet đang được điều khiển
FIGHT_SPEED = 170.0


def clampx(x): return max(X0, min(X1, x))
def clampy(y): return max(Y0, min(Y1, y))


def ascii_text(s):
    """Font mặc định của pygame không có dấu tiếng Việt: bỏ dấu khi vẽ chữ."""
    s = s.replace("Đ", "D").replace("đ", "d")
    if unicodedata is None:
        return "".join(c for c in s if ord(c) < 128)
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


class Pet(Actor):
    def __init__(self, name, lv=1, exp=0):
        super().__init__(name, "pet")
        self.lv, self.exp = lv, exp
        self.map = MAPS[0]["id"]
        self.x, self.y = random.uniform(X0 + 100, X1 - 100), random.uniform(Y0 + 100, Y1 - 100)
        self.tx = self.ty = None
        self.path = self.dest = None     # đường đi trên tilemap
        self.stuck = 0.0
        self.deck = False                # đang đi TRÊN cầu
        self.fade = 0.0                  # mờ khi thân chồng lên vùng cấm
        self.stroll = 1.0                # hệ số tốc độ chuyến đi lang thang
        self.dwell = None                # (ngắn, dài) giây đứng nghỉ khi tới điểm hẹn
        self.placed = True               # trong chuẩn bị trận: đã thả vào map chưa
        self.cdt = 0.0
        self.wait = random.uniform(0.5, 3)
        self.z = self.vz = 0.0
        self.jumping = False
        self.hurt_t = 0.0
        self.set_stats()

    def set_stats(self):
        b = {**PET_BATTLE_DEFAULT, **PET_BATTLE.get(self.name, {})}
        self.maxhp = b["hp"] * (1 + LEVEL_CFG["hpPerLv"] * (self.lv - 1))
        self.dmg = b["dmg"] * (1 + LEVEL_CFG["dmgPerLv"] * (self.lv - 1))
        self.range, self.cd = b["range"], b["cd"]
        self.hp = self.maxhp

    def add_exp(self, n):
        self.exp += n
        up = 0
        while self.lv < LEVEL_CFG["max"] and self.exp >= pet_exp_need(self.lv):
            self.exp -= pet_exp_need(self.lv)
            self.lv += 1
            up += 1
        if up:
            self.set_stats()
        return up


class Enemy(Actor):
    def __init__(self, kind, wave_i):
        super().__init__(kind, "enemy")
        d = self.d
        g = 1 + BATTLE_CFG["hpGrow"] * wave_i
        self.maxhp = self.hp = d["hp"] * g
        self.dmg = d["dmg"] * (1 + 0.1 * wave_i)
        self.x, self.y = X1 - 20, random.uniform(Y0 + 60, Y1 - 40)
        self.face_left = True
        self.cdt = random.uniform(0, d["cd"])
        self.dead = False
        self.fade = 1.0
        self.hit_done = False
        self.hurt_t = 0.0
        self.set_state("walk")


class Game:
    def __init__(self):
        self.screen = pygame.display.set_mode(WIN)
        pygame.display.set_caption("Chien Thu Hon Chien")
        self.font = pygame.font.Font(None, 24)
        self.big = pygame.font.Font(None, 52)
        self.small = pygame.font.Font(None, 20)
        self.touch = Touch(WIN)
        sv = save.load()
        self.map_i = sv.get("map", 0) % len(MAPS)
        self.tms = {}
        for m in MAPS:
            if m.get("tilemap"):
                try:
                    self.tms[m["id"]] = tm.Tilemap(m, S)
                except Exception as e:   # map vẫn dùng được bằng ảnh nền
                    print("[tilemap]", m["id"], e)
        stats = sv.get("pets", {})
        self.pets = []
        for d in PET_DEF:
            st = stats.get(d["name"], [1, 0])
            p = Pet(d["name"], st[0], st[1])
            if len(st) >= 5 and map_by_id(st[2]):
                self.place_pet(p, st[2], st[3], st[4])
            else:
                self.place_pet(p, MAPS[0]["id"])
            self.pets.append(p)
        self.selected = None
        self.mode = "free"
        self.overview = False
        self.ov_tiles, self.ov_drag = [], None
        self.toast_msg, self.toast_t = "", 0.0
        self.picked, self.fighters = [], []
        self.prev, self.prev_map_i = {}, 0
        self.cards, self.prep_cards, self.card_drag = [], [], None
        self.speed = 1
        self.auto = True
        self.atk_req = False
        self.buttons = []
        self.floats, self.projs, self.enemies = [], [], []
        self.result = None
        self.clock_t = 0.0
        self.save_t = 0.0
        self.mouse = (0, 0)
        self.cam = [0.0, 0.0]
        self.cam_snap(center_pets=True)

    # ---------- tiện ích ----------
    @property
    def mid(self): return MAPS[self.map_i]["id"]

    def battle_mid(self):
        return BATTLE_CFG["map"] if map_by_id(BATTLE_CFG["map"]) else MAPS[-1]["id"]

    def scene_mid(self):
        return self.battle_mid() if self.mode in ("prep", "fight", "result") else self.mid

    def toast(self, m, t=2.2): self.toast_msg, self.toast_t = m, t

    def persist(self):
        if self.mode in ("prep", "fight", "result"):
            home = lambda p: self.prev.get(p, (p.map, p.x, p.y))   # lưu vị trí TRƯỚC trận
        else:
            home = lambda p: (p.map, p.x, p.y)
        pets = {}
        for p in self.pets:
            m, x, y = home(p)
            pets[p.name] = [p.lv, p.exp, m, round(x, 1), round(y, 1)]
        save.store({"map": self.map_i, "pets": pets})

    def world_size(self, mid):
        T = self.tms.get(mid)
        return (T.w, T.h) if T else (CW, CH)

    def clamp_xy(self, mid, x, y):
        T = self.tms.get(mid)
        if T:
            return max(100, min(T.w - 100, x)), max(180, min(T.h - 74, y))
        return clampx(x), clampy(y)

    def random_pos(self, mid):
        T = self.tms.get(mid)
        if T and T.cells:
            k = random.choice(T.cells)
            return (k % T.mw + .5) * T.ts, (k // T.mw + .5) * T.ts
        return random.uniform(X0 + 100, X1 - 100), random.uniform(Y0 + 100, Y1 - 100)

    def place_pet(self, p, mid, x=None, y=None):
        """Đặt pet vào map `mid` (map dạng ô thì đưa tới chỗ đi được gần nhất)."""
        p.map = mid
        if x is None:
            x, y = self.random_pos(mid)
        p.x, p.y = self.clamp_xy(mid, x, y)
        p.tx = p.ty = None
        p.path = p.dest = None
        p.deck = False
        p.dwell = None
        p.stroll = 1.0
        T = self.tms.get(mid)
        if T and not tm.stand_ok(T, p.x, p.y, False):
            tm.snap(T, p)

    def pets_on(self, mid): return [p for p in self.pets if p.map == mid]

    def scene_pets(self, mid):
        if self.mode in ("prep", "fight", "result"):
            return [p for p in self.picked if p.placed and mid == self.battle_mid()]
        return self.pets_on(mid)

    # ---------- camera ----------
    def cam_goal(self, center_pets=False):
        mid = self.scene_mid()
        T = self.tms.get(mid)
        if not T:
            return 0.0, 0.0
        mx, my = max(0, T.w - CW), max(0, T.h - CH)
        sel = self.selected if (self.selected and self.selected.map == mid) else None
        tx = ty = None
        if sel:
            tx, ty = sel.x, sel.y - 60
        elif self.mode == "fight" and self.fighters:
            tx = sum(p.x for p in self.fighters) / len(self.fighters)
            ty = sum(p.y for p in self.fighters) / len(self.fighters) - 60
        elif center_pets:
            ps = self.scene_pets(mid)
            if ps:
                tx, ty = sum(p.x for p in ps) / len(ps), sum(p.y for p in ps) / len(ps) - 60
        if tx is None:
            return max(0, min(mx, self.cam[0])), max(0, min(my, self.cam[1]))
        return max(0, min(mx, tx - CW / 2)), max(0, min(my, ty - CH / 2))

    def cam_snap(self, center_pets=False):
        self.cam = list(self.cam_goal(center_pets))

    def cam_update(self, dt):
        gx, gy = self.cam_goal()
        k = 1 - math.exp(-dt * 6)
        self.cam[0] += (gx - self.cam[0]) * k
        self.cam[1] += (gy - self.cam[1]) * k

    def offs(self):
        """Toạ độ màn hình của gốc thế giới (đã trừ camera, làm tròn để nền và ô ảnh khít nhau)."""
        if self.tms.get(self.scene_mid()):
            return VIEW_RECT.x - round(self.cam[0] * S), VIEW_RECT.y - round(self.cam[1] * S)
        return VIEW_RECT.x, VIEW_RECT.y

    def to_world(self, sx, sy):
        ox, oy = self.offs()
        return (sx - ox) / S, (sy - oy) / S

    def pet_at(self, wx, wy, pool):
        best, bd = None, 1e9
        for p in pool:
            if abs(wx - p.x) < 60 and -p.h * 1.05 < wy - p.y < 20:
                d = abs(wx - p.x) + abs(wy - p.y)
                if d < bd: best, bd = p, d
        return best

    def select(self, p):
        self.selected = p

    def auto_select(self):
        pool = [p for p in self.fighters if p.hp > 0] if self.mode == "fight" else self.pets_on(self.mid)
        if pool and self.selected not in pool:
            self.selected = pool[0]

    # ---------- sự kiện ----------
    def event(self, e):
        t = e.type
        W, H = WIN
        if t in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
            kind = {pygame.FINGERDOWN: "down", pygame.FINGERMOTION: "move", pygame.FINGERUP: "up"}[t]
            pid = ("f", e.finger_id)
            if self.touch.handle(kind, pid, (e.x * W, e.y * H)) and kind == "down" and self.touch.joy_id == pid:
                self.auto_select()
            return
        if t in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
            if t != pygame.MOUSEMOTION and e.button != 1:
                return
            kind = "move" if t == pygame.MOUSEMOTION else ("down" if t == pygame.MOUSEBUTTONDOWN else "up")
            pos = e.pos
            self.mouse = pos
            fake = getattr(e, "touch", False)   # chuột giả do ngón tay sinh ra: ngón tay đã được xử lý ở trên
            if self.touch.on:
                if fake:
                    if kind == "down" and self.touch.hit(pos):
                        return
                elif self.touch.tracking("m") or (kind == "down" and self.touch.hit(pos)):
                    if self.touch.handle(kind, "m", pos) and kind == "down" and self.touch.joy_id == "m":
                        self.auto_select()
                    return
            if kind == "down":
                self.on_down(pos)
            elif kind == "move":
                self.on_move(pos)
            else:
                self.on_up(pos)
        elif t == pygame.KEYDOWN:
            if e.key == pygame.K_SPACE and self.mode == "free":
                self.do_jump()
            elif e.key == pygame.K_RETURN:
                self.do_attack()
            elif e.key == pygame.K_ESCAPE:
                self.selected = None
                if self.overview:
                    self.overview = False

    def do_jump(self):
        p = self.selected
        if p and not p.jumping and self.mode == "free":
            p.jumping, p.vz = True, JUMP_V

    def do_attack(self):
        if self.mode == "free" and self.selected:
            self.selected.set_state("attack", True)
        elif self.mode == "fight":
            self.atk_req = True

    def on_down(self, pos):
        for r, fn in self.buttons:
            if r.collidepoint(pos):
                fn()
                return
        if self.mode == "free":
            self.ov_down(pos) if self.overview else self.free_click(pos)
        elif self.mode == "pick":
            hit = self.pick_card_at(pos)
            if hit: self.toggle_pick(hit)
        elif self.mode == "prep":
            for p, r in self.prep_cards:
                if r.collidepoint(pos):
                    self.card_drag = {"p": p, "p0": pos, "moved": False}
                    break
        elif self.mode == "fight":
            wx, wy = self.to_world(*pos)
            hit = self.pet_at(wx, wy, [p for p in self.fighters if p.hp > 0])
            if hit:
                self.selected = None if hit is self.selected else hit
            elif self.selected and self.selected.hp > 0 and VIEW_RECT.collidepoint(pos):
                self.order_move(self.selected, wx, wy)

    def on_move(self, pos):
        if self.mode == "free" and self.overview:
            self.ov_move(pos)
        elif self.mode == "prep" and self.card_drag:
            d = self.card_drag
            if not d["moved"] and math.hypot(pos[0] - d["p0"][0], pos[1] - d["p0"][1]) > 6:
                d["moved"] = True

    def on_up(self, pos):
        if self.mode == "free" and self.overview:
            self.ov_up(pos)
        elif self.mode == "prep" and self.card_drag:
            self.prep_drop(pos)

    # ---------- free ----------
    def free_click(self, pos):
        wx, wy = self.to_world(*pos)
        hit = self.pet_at(wx, wy, self.pets_on(self.mid))
        if hit:
            self.selected = None if hit is self.selected else hit
        elif self.selected and self.selected.map == self.mid and VIEW_RECT.collidepoint(pos):
            self.order_move(self.selected, wx, wy)
            self.selected.wait = random.uniform(1.5, 5)

    def order_move(self, p, x, y):
        p.tx, p.ty = self.clamp_xy(p.map, x, y)
        p.path = p.dest = None
        p.dwell = None
        p.stroll = 1.0

    def cancel_move(self, p):
        p.tx = p.ty = None
        p.path = p.dest = None
        p.dwell = None

    def next_map(self):
        self.map_i = (self.map_i + 1) % len(MAPS)
        self.cam_snap(center_pets=True)
        self.persist()

    def toggle_overview(self):
        self.overview = not self.overview
        self.card_drag = self.ov_drag = None

    # ---------- xem toàn cảnh ----------
    def ov_tile_at(self, pos):
        return next((t for t in self.ov_tiles if t["rect"].collidepoint(pos)), None)

    def ov_world(self, tl, pos):
        x, y = (pos[0] - tl["ox"]) / tl["k"], (pos[1] - tl["oy"]) / tl["k"]
        return self.clamp_xy(tl["id"], x, y)

    def ov_down(self, pos):
        tl = self.ov_tile_at(pos)
        if not tl:
            return
        wx, wy = self.ov_world(tl, pos)
        hit = self.pet_at(wx, wy, self.pets_on(tl["id"]))
        if hit:
            hit.tx = None
            self.ov_drag = {"p": hit, "p0": pos, "moved": False, "orig": (hit.map, hit.x, hit.y)}
        elif pygame.Rect(tl["rect"].x, tl["rect"].y, tl["lw"], 28).collidepoint(pos):   # bấm nhãn: vào map đó
            self.map_i = next(i for i, m in enumerate(MAPS) if m["id"] == tl["id"])
            self.overview = False
            self.cam_snap(center_pets=True)
            self.persist()
        elif self.selected and self.selected.map == tl["id"]:
            self.order_move(self.selected, wx, wy)
        else:
            self.selected = None

    def ov_move(self, pos):
        d = self.ov_drag
        if not d:
            return
        if not d["moved"] and math.hypot(pos[0] - d["p0"][0], pos[1] - d["p0"][1]) < 10:
            return
        d["moved"] = True
        tl = self.ov_tile_at(pos)
        if tl:
            p = d["p"]
            p.map = tl["id"]
            p.x, p.y = self.ov_world(tl, pos)
            self.cancel_move(p)

    def ov_up(self, pos):
        d, self.ov_drag = self.ov_drag, None
        if not d:
            return
        p = d["p"]
        if not d["moved"]:
            self.selected = p
            return
        tl = self.ov_tile_at(pos)
        if not tl:   # thả ngoài ô: trả về chỗ cũ
            self.place_pet(p, d["orig"][0], d["orig"][1], d["orig"][2])
            return
        wx, wy = self.ov_world(tl, pos)
        self.place_pet(p, tl["id"], wx, wy)
        self.toast("%s da chuyen sang %s" % (p.name, ascii_text(map_by_id(tl["id"])["name"])))
        self.persist()

    # ---------- chọn đội ----------
    def pick_card_at(self, pos):
        for p, r in self.cards:
            if r.collidepoint(pos): return p
        return None

    def toggle_pick(self, p):
        if p in self.picked: self.picked.remove(p)
        elif len(self.picked) < BATTLE_CFG["maxPets"]: self.picked.append(p)
        else: self.toast("Toi da %d thu" % BATTLE_CFG["maxPets"])

    def start_pick(self):
        self.mode, self.picked = "pick", []
        self.selected = None
        self.overview = False
        self.touch.reset()

    # ---------- chuẩn bị ----------
    def slot_pos(self, i):
        return 380 + (i % 2) * 120, 300 + i * 110

    def start_prep(self):
        if not self.picked:
            self.toast("Chon it nhat 1 thu")
            return
        self.mode = "prep"
        self.prev = {p: (p.map, p.x, p.y) for p in self.picked}
        self.prev_map_i = self.map_i
        self.map_i = next(i for i, m in enumerate(MAPS) if m["id"] == self.battle_mid())
        for i, p in enumerate(self.picked):
            self.place_pet(p, self.battle_mid(), *self.slot_pos(i))
            p.placed = True
            p.face_left = False
            self.reset_fighter(p)
        self.selected = None
        self.cam_snap(center_pets=True)

    def reset_fighter(self, p):
        p.hp = p.maxhp
        p.z = p.vz = 0
        p.jumping = False
        p.cdt = 0.0
        p.hit_done = False
        p.set_state("idle")

    def placed_count(self): return sum(1 for p in self.picked if p.placed)

    def prep_back(self):
        self.restore_pets()
        self.mode = "pick"

    def prep_drop(self, pos):
        d, self.card_drag = self.card_drag, None
        p = d["p"]
        if d["moved"]:
            if VIEW_RECT.collidepoint(pos) and pos[1] < WIN[1] - CARD_BAR_H:
                wx, wy = self.to_world(*pos)
                self.place_pet(p, self.battle_mid(), wx, wy)
                p.placed = True
                p.face_left = False
                self.reset_fighter(p)
            return
        if p.placed:   # bấm thẻ đã thả = thu hồi
            p.placed = False
        else:
            i = self.picked.index(p)
            self.place_pet(p, self.battle_mid(), *self.slot_pos(i))
            p.placed = True
            p.face_left = False

    # ---------- trận ----------
    def start_fight(self):
        self.fighters = [p for p in self.picked if p.placed]
        if not self.fighters:
            self.toast("Tha it nhat 1 thu vao map")
            return
        self.mode = "fight"
        self.selected = None
        for p in self.fighters:
            self.reset_fighter(p)
            self.cancel_move(p)
        self.wave, self.spawned, self.spawn_t, self.rest = 0, 0, 0.5, 0.0
        self.enemies, self.projs, self.floats = [], [], []
        self.kills = 0
        self.touch.reset()

    def end_fight(self, win):
        for p in self.fighters:
            gain = LEVEL_CFG["expKill"] * self.kills
            gain += LEVEL_CFG["expWin"] if win else 0
            if not win: gain = int(gain * LEVEL_CFG["expLose"])
            p.lv_up = p.add_exp(gain)
            p.gain = gain
        self.result = (win, [(p.name, p.gain, p.lv, p.lv_up) for p in self.fighters])
        self.mode = "result"
        self.persist()

    def restore_pets(self):
        """Thoát trận / chuẩn bị: trả pet về map và vị trí trước đó."""
        for p, (m, x, y) in self.prev.items():
            p.placed = True
            self.place_pet(p, m, x, y)
            p.hp = p.maxhp
            self.reset_fighter(p)
        self.prev = {}
        self.map_i = self.prev_map_i
        self.selected = None
        self.cam_snap(center_pets=True)

    def back_free(self):
        self.restore_pets()
        self.mode = "free"
        self.result = None
        self.fighters, self.enemies, self.projs, self.floats = [], [], [], []
        self.persist()

    # ---------- cập nhật ----------
    def update(self, dt):
        self.clock_t += dt
        self.toast_t = max(0, self.toast_t - dt)
        self.save_t += dt
        if self.save_t >= 10:   # tự lưu: trên web đóng tab không phát sự kiện thoát
            self.save_t = 0.0
            if self.mode in ("free", "pick"):
                self.persist()
        self.touch.on = (self.mode == "fight") or (self.mode == "free" and not self.overview)
        self.touch.show_jump = self.mode == "free"
        if self.mode == "fight":
            dt *= self.speed
            self.upd_fight(dt)
        elif self.mode in ("free", "pick"):
            self.upd_free(dt)
        else:   # prep / result: pet đứng yên, chỉ chạy hoạt ảnh
            for p in (self.picked if self.mode == "prep" else self.fighters):
                p.t += dt
        self.cam_update(dt)
        for f in self.floats: f[2] -= 60 * dt; f[4] -= dt
        self.floats = [f for f in self.floats if f[4] > 0]

    def move_vec(self):
        keys = pygame.key.get_pressed()
        kx = keys[pygame.K_d] - keys[pygame.K_a] + keys[pygame.K_RIGHT] - keys[pygame.K_LEFT]
        ky = keys[pygame.K_s] - keys[pygame.K_w] + keys[pygame.K_DOWN] - keys[pygame.K_UP]
        if kx or ky:
            n = math.hypot(kx, ky)
            return kx / n, ky / n
        return self.touch.vec

    def move_pet(self, p, nx, ny, dt):
        T = self.tms.get(p.map)
        if T:
            return tm.try_move(T, p, nx, ny, dt)
        p.x, p.y = clampx(nx), clampy(ny)
        return False

    def step_target(self, p, T, dt, speed):
        """Đi tới (tx, ty); trên map dạng ô thì tự tìm đường vòng vật cản. Trả về True nếu đang di chuyển."""
        if p.tx is None:
            return False
        if T is None:
            dx, dy = p.tx - p.x, p.ty - p.y
            d = math.hypot(dx, dy)
            if d < 4:
                self.arrive(p)
                return False
            k = min(1.0, speed * dt / d)
            p.x, p.y = clampx(p.x + dx * k), clampy(p.y + dy * k)
            if abs(dx) > 1:
                p.face_left = dx < 0
            return True
        if p.path is None or p.dest != (p.tx, p.ty):
            path = tm.find_path(T, p.x, p.y, p.tx, p.ty, p.deck)
            p.dest = (p.tx, p.ty)
            if not path:
                self.cancel_move(p)
                return False
            p.path = path
        if not p.path:
            self.arrive(p)
            return False
        wp = p.path[0]
        dx, dy = wp["x"] - p.x, wp["y"] - p.y
        d = math.hypot(dx, dy)
        L = speed * dt
        reach = d <= max(L, 2.0)
        nx, ny = (wp["x"], wp["y"]) if reach else (p.x + dx / d * L, p.y + dy / d * L)
        if abs(dx) > 1:
            p.face_left = dx < 0
        if tm.try_move(T, p, nx, ny, dt):
            p.stuck += dt
            if p.stuck > 0.6:   # kẹt: bỏ chuyến đi
                p.stuck = 0.0
                self.cancel_move(p)
            return False
        p.stuck = 0.0
        if reach:
            p.path.pop(0)
            if not p.path:
                self.arrive(p)
        return True

    def arrive(self, p):
        if p.dwell:
            p.wait = random.uniform(*p.dwell)
        self.cancel_move(p)

    def upd_free(self, dt):
        vx, vy = self.move_vec()
        if self.touch.pop_atk():
            self.do_attack()
        if self.touch.pop_jump():
            self.do_jump()
        n = math.hypot(vx, vy)
        for p in self.pets:
            p.t += dt
            T = self.tms.get(p.map)
            sel = p is self.selected and self.mode == "free"
            if T and not tm.stand_ok(T, p.x, p.y, p.deck):
                tm.snap(T, p)
            moving = False
            if sel and n > 0.01:
                self.cancel_move(p)
                sp = RUN_SPEED * min(1.0, n)
                self.move_pet(p, p.x + vx / n * sp * dt, p.y + vy / n * sp * dt, dt)
                if abs(vx) > 0.05:
                    p.face_left = vx < 0
                moving = True
            else:
                moving = self.step_target(p, T, dt, RUN_SPEED if sel else KEY_SPEED_WALK * p.stroll)
                if not sel and not moving and p.state != "attack":
                    p.wait -= dt
                    if p.wait <= 0:
                        self.wander(p, T)
            if p.jumping:
                p.z += p.vz * dt; p.vz -= GRAV * dt
                if p.z <= 0: p.z = p.vz = 0; p.jumping = False
            if p.jumping:
                p.set_state("jumpup" if p.vz > 0 else "jumpfall")
            elif p.state == "attack":
                if p.finished(): p.set_state("idle")
            else:
                fast = sel and moving
                p.set_state(("run" if fast else "walk") if moving else "idle")
            if T:
                f = tm.wall_overlap(T, p) * tm.TM_CFG["wallFade"]
                p.fade += (f - p.fade) * (1 - math.exp(-dt * 12))

    def wander(self, p, T):
        w = tm.pick_wander(T, p, [o for o in self.pets if o.map == p.map]) if T else None
        p.wait = random.uniform(1.5, 5)
        if w:
            q, kind = w
            self.order_move(p, q["x"], q["y"])
            C = tm.TM_CFG["wander"]
            p.stroll = random.uniform(*C["speed"])
            p.dwell = C["dwell"][kind]
        else:
            self.order_move(p, p.x + random.uniform(-300, 300), p.y + random.uniform(-160, 160))

    def upd_fight(self, dt):
        cfg = BATTLE_CFG
        alive_pets = [p for p in self.fighters if p.hp > 0]
        vx, vy = self.move_vec()
        if self.touch.pop_atk():
            self.atk_req = True
        # sinh quái
        if self.wave < len(cfg["waves"]):
            w = cfg["waves"][self.wave]
            if self.spawned < w["count"]:
                self.spawn_t -= dt
                if self.spawn_t <= 0:
                    self.enemies.append(Enemy(w["type"], self.wave)); self.spawned += 1
                    self.spawn_t = w["gap"]
            elif not [e for e in self.enemies if not e.dead]:
                self.rest += dt
                if self.rest >= cfg["waveRest"]:
                    self.wave += 1; self.spawned = 0; self.rest = 0; self.spawn_t = 0.3
                    if self.wave < len(cfg["waves"]): self.toast("Dot %d" % (self.wave + 1))
        elif not [e for e in self.enemies if not e.dead]:
            return self.end_fight(True)
        if not alive_pets:
            return self.end_fight(False)
        # thú
        live_en = [e for e in self.enemies if not e.dead]
        for p in self.fighters:
            p.t += dt; p.hurt_t = max(0, p.hurt_t - dt)
            if p.hp <= 0:
                p.set_state("dead"); continue
            tgt = min(live_en, key=lambda e: math.hypot(e.x - p.x, e.y - p.y), default=None)
            p.cdt = max(0, p.cdt - dt)
            if p.state == "attack":
                fr = p.frames()
                if not p.hit_done and fr and p.t * p.spec().get("fps", 12) >= len(fr) / 2:
                    p.hit_done = True
                    if tgt and math.hypot(tgt.x - p.x, tgt.y - p.y) <= p.range + 40:
                        self.hit_enemy(tgt, p.dmg, p)
                if p.finished(): p.set_state("idle")
                continue
            if p is self.selected:   # đang điều khiển tay: cần ảo / WASD, bấm đất để đi, nút đánh
                n = math.hypot(vx, vy)
                if self.atk_req and p.cdt <= 0:
                    p.set_state("attack", True); p.hit_done = False; p.cdt = p.cd
                    if tgt: p.face_left = tgt.x < p.x
                elif n > 0.01:
                    self.cancel_move(p)
                    sp = FIGHT_SPEED * min(1.0, n)
                    p.x, p.y = clampx(p.x + vx / n * sp * dt), clampy(p.y + vy / n * sp * dt)
                    if abs(vx) > 0.05: p.face_left = vx < 0
                    p.set_state("run")
                elif self.step_target(p, None, dt, FIGHT_SPEED):
                    p.set_state("run")
                else:
                    p.set_state("idle")
                continue
            if not self.auto:
                p.set_state("idle"); continue
            if tgt:
                d = math.hypot(tgt.x - p.x, tgt.y - p.y)
                p.face_left = tgt.x < p.x
                if d > p.range * 0.9:
                    ang = math.atan2(tgt.y - p.y, tgt.x - p.x)
                    p.x = clampx(p.x + math.cos(ang) * 150 * dt); p.y = clampy(p.y + math.sin(ang) * 150 * dt)
                    p.set_state("run")
                elif p.cdt <= 0:
                    p.set_state("attack", True); p.hit_done = False; p.cdt = p.cd
                else:
                    p.set_state("idle")
            else:
                p.set_state("idle")
        self.atk_req = False
        # quái
        for e in self.enemies:
            e.t += dt; e.hurt_t = max(0, e.hurt_t - dt)
            if e.dead:
                if e.finished(): e.fade -= dt * 0.8
                continue
            d = e.d
            tgt = min(alive_pets, key=lambda p: math.hypot(p.x - e.x, p.y - e.y), default=None)
            if not tgt: continue
            dist = math.hypot(tgt.x - e.x, tgt.y - e.y)
            e.face_left = tgt.x < e.x
            e.cdt = max(0, e.cdt - dt)
            if e.state == "attack":
                fr = e.frames(); hit = d["anim"]["attack"]["hitAt"]
                if not e.hit_done and e.t * e.spec().get("fps", 12) >= (hit or len(fr) / 2):
                    e.hit_done = True
                    if "proj" in d:
                        self.projs.append(self.make_proj(e, tgt))
                    elif dist <= d["range"] + 30:
                        self.hit_pet(tgt, e.dmg)
                if e.finished(): e.set_state("idle")
                continue
            if e.state == "hurt":
                if e.finished(): e.set_state("walk")
                continue
            stop = d.get("stop", d["range"] * 0.8)
            if dist > stop:
                sp = d["speed"] * (d.get("runMul", 1) if dist > d["range"] * 1.3 and "runMul" in d else 1)
                ang = math.atan2(tgt.y - e.y, tgt.x - e.x)
                e.x += math.cos(ang) * sp * dt * 1.6; e.y = clampy(e.y + math.sin(ang) * sp * dt * 1.6)
                e.set_state("walk")
            elif e.cdt <= 0:
                e.set_state("attack", True); e.hit_done = False; e.cdt = d["cd"]
            else:
                e.set_state("idle")
        self.enemies = [e for e in self.enemies if e.fade > 0]
        # đạn
        for pr in self.projs:
            pr["x"] += pr["vx"] * dt; pr["y"] += pr["vy"] * dt; pr["life"] -= dt; pr["rot"] += 9 * dt
            for p in alive_pets:
                if math.hypot(p.x - pr["x"], p.y - 40 - pr["y"]) < 50:
                    self.hit_pet(p, pr["dmg"]); pr["life"] = 0; break
        self.projs = [p for p in self.projs if p["life"] > 0]

    def make_proj(self, e, tgt):
        pj = e.d["proj"]
        sx = e.x + (-1 if e.face_left else 1) * pj["dx"]; sy = e.y - pj["dy"] * 2
        ang = math.atan2(tgt.y - 40 - sy, tgt.x - sx)
        return {"x": sx, "y": sy, "vx": math.cos(ang) * pj["speed"], "vy": math.sin(ang) * pj["speed"],
                "life": pj["life"], "dmg": e.dmg, "rot": 0.0}

    def hit_enemy(self, e, dmg, src):
        e.hp -= dmg; self.floats.append([e.x, e.y - e.h, e.y - e.h, "-%d" % dmg, 0.8, (255, 220, 80)])
        if e.hp <= 0:
            e.dead = True; self.kills += 1
            e.set_state("dead" if random.random() < 0.5 else "dead2", True)
        else:
            e.set_state("hurt", True)

    def hit_pet(self, p, dmg):
        p.hp -= dmg
        self.floats.append([p.x, p.y - p.h, p.y - p.h, "-%d" % dmg, 0.8, (255, 90, 90)])
        if p.hp <= 0: p.hp = 0; p.set_state("dead", True)

    # ---------- vẽ ----------
    def btn(self, x, label, fn, w=130, on=False, y=6, h=BAR_H - 12):
        r = pygame.Rect(x, y, w, h)
        pygame.draw.rect(self.screen, (255, 200, 60) if on else (70, 90, 120), r, border_radius=8)
        t = self.font.render(label, True, (20, 20, 30) if on else (255, 255, 255))
        self.screen.blit(t, t.get_rect(center=r.center))
        self.buttons.append((r, fn))
        return x + w + 8

    def draw_bar(self, a, b, r, k, ox, oy):
        w = 70 * k * 2
        x, y = ox + a * k - w / 2, oy + b * k
        pygame.draw.rect(self.screen, (40, 40, 40), (x, y, w, 7))
        pygame.draw.rect(self.screen, (90, 220, 90) if r > .35 else (230, 80, 60), (x, y, w * max(0, r), 7))

    def draw_pet(self, a, k, ox, oy, small=False):
        scr = self.screen
        if not small:
            sh = pygame.Surface((max(2, int(70 * k)), max(2, int(18 * k))), pygame.SRCALPHA)
            pygame.draw.ellipse(sh, (0, 0, 0, 90), sh.get_rect())
            scr.blit(sh, (ox + a.x * k - sh.get_width() / 2, oy + a.y * k - sh.get_height() / 2))
        ay = a.y; a.y -= a.z
        dead = a.state == "dead"
        alpha = 255 if a.fade < 0.01 else int(255 * (1 - a.fade))
        a.draw(scr, k, ox, oy, loop=not dead, alpha=alpha, tint=(90, 50, 50) if a.hurt_t > 0 else None)
        a.y = ay
        if a is self.selected:
            pygame.draw.ellipse(scr, (255, 230, 90), (ox + a.x * k - 40 * k, oy + a.y * k - 10 * k, 80 * k, 20 * k), 3 if not small else 2)
        if small:
            return
        if self.mode == "fight" and not dead:
            self.draw_bar(a.x, a.y - a.h - 8, a.hp / a.maxhp, k, ox, oy)
        elif self.mode == "free":
            l = self.small.render(f"{a.name} Lv{a.lv}", True, (255, 255, 255))
            scr.blit(l, (ox + a.x * k - l.get_width() / 2, oy + (a.y - a.h - 18) * k))

    def draw_scene(self, mid, k, ox, oy, clip=None, overview=False):
        """Vẽ 1 map: nền, pet / quái / cây / nhà xếp theo trục y, đạn, chữ bay."""
        scr = self.screen
        T = self.tms.get(mid)
        old = scr.get_clip()
        if clip is not None:
            scr.set_clip(clip)
        pets = self.scene_pets(mid)
        fight_here = self.mode in ("fight", "result") and mid == self.battle_mid()
        items = []
        if T:
            if overview:
                scr.blit(T.scaled_under((round(T.w * k), round(T.h * k))), (ox, oy))
                items += [(p.y, 0, p) for p in pets]
            else:
                scr.blit(T.under, (ox, oy))
                items += [(tm.pet_sort_y(T, p), 0, p) for p in pets]
                cx0, cy0 = self.cam
                items += [(y, kind, obj) for y, kind, obj in T.view_items(cx0, cy0, CW, CH)]
        else:
            mdef = map_by_id(mid)
            scr.blit(assets.background(mdef, (round(CW * k), round(CH * k))), (ox, oy))
            items += [(p.y, 0, p) for p in pets]
        if fight_here:
            items += [(e.y, 1, e) for e in self.enemies]
        for y, kind, obj in sorted(items, key=lambda t: t[0]):
            if kind == 0:
                self.draw_pet(obj, k, ox, oy, small=overview)
            elif kind == 1:
                obj.draw(scr, k, ox, oy, loop=not obj.dead, alpha=int(255 * max(0, obj.fade)))
                if not obj.dead and not overview:
                    self.draw_bar(obj.x, obj.y - obj.h - 8, obj.hp / obj.maxhp, k, ox, oy)
            else:
                T.draw_item(scr, kind, obj, ox, oy)
        if T and not overview:   # pet đi DƯỚI cầu: vẽ lại cầu đè lên pet, rồi vẽ lại pet đang đi TRÊN cầu
            redrawn = False
            for p in pets:
                gx, gy = math.floor(p.x / T.ts), math.floor(p.y / T.ts)
                if not p.deck and 0 <= gx < T.mw and 0 <= gy < T.mh and T.br[gy * T.mw + gx]:
                    T.draw_bridge_near(scr, p.x, p.y, ox, oy)
                    redrawn = True
            if redrawn:
                for p in pets:
                    if p.deck:
                        self.draw_pet(p, k, ox, oy)
        if fight_here and not overview:
            for pr in self.projs:
                pygame.draw.circle(scr, (210, 210, 190), (ox + pr["x"] * k, oy + pr["y"] * k), max(3, int(14 * k)))
            for f in self.floats:
                t = self.font.render(f[3], True, f[5]); scr.blit(t, (ox + f[0] * k, oy + f[2] * k))
        scr.set_clip(old)

    def draw_overview(self):
        scr = self.screen
        n = len(MAPS)
        cols = 1 if n <= 1 else 2 if n <= 4 else 3
        rows = math.ceil(n / cols)
        pad = gap = 14
        aw = (WIN[0] - pad * 2 - gap * (cols - 1)) / cols
        ah = (WIN[1] - BAR_H - pad * 2 - gap * (rows - 1)) / rows
        self.ov_tiles = []
        for i, m in enumerate(MAPS):
            c, r = i % cols, i // cols
            rect = pygame.Rect(round(pad + c * (aw + gap)), round(BAR_H + pad + r * (ah + gap)), round(aw), round(ah))
            WW, WH = self.world_size(m["id"])
            k = min(rect.w / WW, rect.h / WH)
            ox, oy = rect.x + (rect.w - WW * k) / 2, rect.y + (rect.h - WH * k) / 2
            pygame.draw.rect(scr, (16, 32, 10), rect)
            self.draw_scene(m["id"], k, ox, oy, clip=rect, overview=True)
            cur = m["id"] == self.mid
            pygame.draw.rect(scr, (255, 213, 74) if cur else (130, 140, 150), rect, 4 if cur else 2)
            lab = self.font.render("%s - %d pet" % (ascii_text(m["name"]), len(self.pets_on(m["id"]))), True, (255, 255, 255))
            lw = lab.get_width() + 20
            pygame.draw.rect(scr, (0, 0, 0), (rect.x + 6, rect.y + 6, lw, 24))
            scr.blit(lab, (rect.x + 16, rect.y + 11))
            self.ov_tiles.append({"id": m["id"], "rect": rect, "k": k, "ox": ox, "oy": oy, "lw": lw + 6})

    def thumb(self, p, h):
        fr = p.frames("idle")
        if not fr:
            return None
        sp = p.spec("idle")
        im = fr[int(self.clock_t * sp.get("fps", 12)) % len(fr)]
        k = h / im.get_height()
        return assets.scaled(im, im.get_width() * k, h, p.sprite_left)

    def draw(self):
        scr = self.screen
        scr.fill((18, 22, 30))
        self.buttons = []
        x = 8
        if self.mode == "free" and self.overview:
            self.draw_overview()
            x = self.btn(x, "Quay lai map", self.toggle_overview, 150, on=True)
            h = self.small.render("Keo pet sang map khac | bam ten map de vao | bam dat de di chuyen", True, (200, 210, 230))
            scr.blit(h, (x + 10, 14))
        else:
            mid = self.scene_mid()
            ox, oy = self.offs()
            self.draw_scene(mid, S, ox, oy, clip=VIEW_RECT)
            if self.mode == "free":
                x = self.btn(x, "Chien dau", self.start_pick, on=True)
                x = self.btn(x, "Map: " + MAPS[self.map_i]["id"], self.next_map, 170)
                x = self.btn(x, "Toan canh", self.toggle_overview, 130)
                h = self.small.render("Bam chon thu | bam dat di chuyen | WASD / can ao | Space nhay | Enter danh", True, (200, 210, 230))
                scr.blit(h, (x + 10, 14))
            elif self.mode == "fight":
                x = self.btn(x, "Toc do x%d" % self.speed, lambda: setattr(self, "speed", {1: 2, 2: 4, 4: 1}[self.speed]))
                x = self.btn(x, "Tu dong: " + ("Bat" if self.auto else "Tat"), lambda: setattr(self, "auto", not self.auto), 150, on=self.auto)
                x = self.btn(x, "Thoat", lambda: self.end_fight(False), 90)
                t = self.font.render("Dot %d/%d" % (min(self.wave + 1, len(BATTLE_CFG["waves"])), len(BATTLE_CFG["waves"])), True, (255, 255, 255))
                scr.blit(t, (x + 10, 14))
            elif self.mode == "pick":
                self.draw_pick()
            elif self.mode == "prep":
                self.draw_prep()
            elif self.mode == "result":
                self.draw_result()
        self.touch.draw(scr, self.small, self.move_vec() if self.touch.joy_id is None else (0, 0),
                        "DANH")
        if self.toast_t > 0:
            t = self.font.render(self.toast_msg, True, (255, 255, 255))
            r = t.get_rect(center=(WIN[0] // 2, WIN[1] - 40)).inflate(30, 16)
            pygame.draw.rect(scr, (0, 0, 0), r, border_radius=10); scr.blit(t, t.get_rect(center=r.center))

    def draw_pick(self):
        scr = self.screen
        ov = pygame.Surface(WIN, pygame.SRCALPHA); ov.fill((0, 0, 0, 170)); scr.blit(ov, (0, 0))
        t = self.big.render("Chon thu (toi da %d)" % BATTLE_CFG["maxPets"], True, (255, 255, 255))
        scr.blit(t, (WIN[0] // 2 - t.get_width() // 2, 60))
        self.cards = []
        cw, ch, gap = 140, 190, 14
        x0 = (WIN[0] - (cw + gap) * 4 + gap) // 2
        for i, p in enumerate(self.pets):
            r = pygame.Rect(x0 + (i % 4) * (cw + gap), 120 + (i // 4) * (ch + gap), cw, ch)
            on = p in self.picked
            pygame.draw.rect(scr, (255, 200, 60) if on else (60, 76, 100), r, border_radius=12)
            im = self.thumb(p, 100)
            if im:
                scr.blit(im, im.get_rect(center=(r.centerx, r.y + 70)))
            l = self.font.render(f"{p.name}  Lv{p.lv}", True, (20, 20, 30) if on else (255, 255, 255))
            scr.blit(l, l.get_rect(center=(r.centerx, r.bottom - 38)))
            e = self.small.render(f"EXP {p.exp}/{pet_exp_need(p.lv)}", True, (20, 20, 30) if on else (200, 210, 230))
            scr.blit(e, e.get_rect(center=(r.centerx, r.bottom - 16)))
            self.cards.append((p, r))
        by = WIN[1] - 62
        self.btn(WIN[0] // 2 - 140, "Tiep tuc", self.start_prep, 130, on=bool(self.picked), y=by, h=38)
        self.btn(WIN[0] // 2 + 10, "Quay lai", lambda: setattr(self, "mode", "free"), 130, y=by, h=38)

    def draw_prep(self):
        scr = self.screen
        x = self.btn(8, "Bat dau", self.start_fight, 120, on=self.placed_count() > 0)
        x = self.btn(x, "Quay lai", self.prep_back, 110)
        h = self.small.render("Keo the vao map | bam the de tha / thu hoi (%d/%d)" % (self.placed_count(), BATTLE_CFG["maxPets"]),
                              True, (230, 235, 245))
        scr.blit(h, (x + 10, 14))
        bar = pygame.Rect(0, WIN[1] - CARD_BAR_H, WIN[0], CARD_BAR_H)
        ov = pygame.Surface(bar.size, pygame.SRCALPHA); ov.fill((10, 14, 22, 215)); scr.blit(ov, bar.topleft)
        self.prep_cards = []
        for i, p in enumerate(self.picked):
            r = pygame.Rect(16 + i * 112, bar.y + 8, 102, CARD_BAR_H - 16)
            pygame.draw.rect(scr, (255, 200, 60) if p.placed else (60, 76, 100), r, border_radius=10)
            im = self.thumb(p, 60)
            if im:
                scr.blit(im, im.get_rect(center=(r.centerx, r.y + 42)))
            l = self.small.render(p.name, True, (20, 20, 30) if p.placed else (255, 255, 255))
            scr.blit(l, l.get_rect(center=(r.centerx, r.bottom - 14)))
            self.prep_cards.append((p, r))
        d = self.card_drag
        if d and d["moved"]:
            im = self.thumb(d["p"], 90)
            if im:
                scr.blit(im, im.get_rect(midbottom=self.mouse))

    def draw_result(self):
        scr = self.screen
        ov = pygame.Surface(WIN, pygame.SRCALPHA); ov.fill((0, 0, 0, 190)); scr.blit(ov, (0, 0))
        win, rows = self.result
        t = self.big.render("CHIEN THANG!" if win else "THAT BAI", True, (255, 220, 80) if win else (255, 100, 90))
        scr.blit(t, (WIN[0] // 2 - t.get_width() // 2, 100))
        for i, (n, g, lv, up) in enumerate(rows):
            s = f"{n}: +{g} EXP  Lv{lv}" + ("  LEN CAP!" if up else "")
            scr.blit(self.font.render(s, True, (255, 255, 255)), (WIN[0] // 2 - 140, 190 + i * 34))
        r = pygame.Rect(WIN[0] // 2 - 70, 420, 140, 38)
        pygame.draw.rect(scr, (255, 200, 60), r, border_radius=8)
        tt = self.font.render("Tiep tuc", True, (20, 20, 30)); scr.blit(tt, tt.get_rect(center=r.center))
        self.buttons.append((r, self.back_free))
