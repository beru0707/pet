"""Vòng lặp game.

Chế độ: free (thả thú; có thêm xem toàn cảnh), pick (chọn đội), prep (chuẩn bị: kéo thẻ vào map),
fight (đánh theo đợt), result (tổng kết).
"""
import math
import random

import pygame

from . import assets, save, tilemap as tm, ui
from .config import (CW, CH, MAPS, PET_DEF, BATTLE_CFG, LEVEL_CFG, PET_BATTLE, PET_BATTLE_DEFAULT,
                     KEY_SPEED_WALK, SELECTED_SPEED_MUL, ENEMY_TYPES, map_by_id, pet_exp_need)
from .sprites import Actor
from .touch import Touch

WIN = (1280, 640)
BAR_H = 0
S = 0.67                                   # phóng to: map phủ kín cửa sổ, camera đi theo pet
VIEW_RECT = pygame.Rect(0, 0, WIN[0], WIN[1])
VW, VH = WIN[0] / S, WIN[1] / S            # phần thế giới nhìn thấy (đơn vị thế giới)
X0, X1, Y0, Y1 = 90, CW - 90, 170, 960
GRAV, JUMP_V = 2600.0, 900.0
RUN_SPEED = KEY_SPEED_WALK * SELECTED_SPEED_MUL * 2.2     # pet đang được điều khiển
FIGHT_SPEED = 170.0


def clampx(x): return max(X0, min(X1, x))
def clampy(y): return max(Y0, min(Y1, y))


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
        self.mark = False                # đang đi tới điểm người chơi bấm (vẽ vòng đánh dấu)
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
        self._imgs = {}
        self.menu = {"open": False, "tab": "pets", "fp": "all", "fm": "all", "pet": None, "map": None}
        self.menu_cache, self.menu_dirty, self.menu_hits = None, True, []
        self.menu_frame = pygame.Rect(0, 0, 0, 0)
        self.menu_close = pygame.Rect(0, 0, 0, 0)
        self.top_buttons, self.sp_hits = [], []
        self.sp_open = False
        self.banner, self.banner_t = "", 0.0
        self.elapsed, self.dstat, self.prep_bar = 0.0, {}, pygame.Rect(0, 0, 0, 0)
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
            if len(st) >= 5 and st[2] is None:
                p.map = None      # đang ở trong kho
            elif len(st) >= 5 and map_by_id(st[2]):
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
        return self.battle_mid() if self.mode in ("pick", "prep", "fight", "result") else self.mid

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
        ww, wh = self.world_size(mid)
        mx, my = max(0, ww - VW), max(0, wh - VH)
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
        return max(0, min(mx, tx - VW / 2)), max(0, min(my, ty - VH / 2))

    def cam_snap(self, center_pets=False):
        self.cam = list(self.cam_goal(center_pets))

    def cam_update(self, dt):
        gx, gy = self.cam_goal()
        k = 1 - math.exp(-dt * 6)
        self.cam[0] += (gx - self.cam[0]) * k
        self.cam[1] += (gy - self.cam[1]) * k

    def offs(self):
        """Toạ độ màn hình của gốc thế giới (đã trừ camera, làm tròn để nền và ô ảnh khít nhau)."""
        return VIEW_RECT.x - round(self.cam[0] * S), VIEW_RECT.y - round(self.cam[1] * S)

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
            if e.key == pygame.K_SPACE and self.mode in ("free", "fight"):
                self.do_jump()
            elif e.key == pygame.K_RETURN:
                self.do_attack()
            elif e.key == pygame.K_ESCAPE:
                if self.menu["open"]:
                    self.menu_open_set(False)
                    return
                if self.sp_open:
                    self.sp_open = False
                    return
                self.selected = None
                if self.overview:
                    self.overview = False

    def do_jump(self):
        p = self.selected
        if p and not p.jumping and (self.mode == "free" or (self.mode == "fight" and p.hp > 0 and p.state != "attack")):
            p.jumping, p.vz = True, JUMP_V

    def do_attack(self):
        if self.mode == "free" and self.selected:
            self.selected.set_state("attack", True)
        elif self.mode == "fight":
            self.atk_req = True

    def on_down(self, pos):
        if self.mode == "free" and self.menu["open"]:
            self.menu_down(pos)
            return
        if self.mode == "fight" and self.sp_open:
            for r, fn in self.top_buttons + self.sp_hits:
                if r.collidepoint(pos):
                    fn()
                    return
            return
        if self.mode == "free":
            for r, fn in self.top_buttons:
                if r.collidepoint(pos):
                    fn()
                    return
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
                self.selected.mark = True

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
            self.selected.mark = True
            self.selected.wait = random.uniform(1.5, 5)

    def order_move(self, p, x, y):
        p.tx, p.ty = self.clamp_xy(p.map, x, y)
        p.mark = False
        p.path = p.dest = None
        p.dwell = None
        p.stroll = 1.0

    def cancel_move(self, p):
        p.mark = False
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
        self.toast("%s đã chuyển sang %s" % (p.name, map_by_id(tl["id"])["name"]))
        self.persist()

    # ---------- chọn đội ----------
    def pick_card_at(self, pos):
        for p, r in self.cards:
            if r.collidepoint(pos): return p
        return None

    def toggle_pick(self, p):
        if p in self.picked: self.picked.remove(p)
        elif len(self.picked) < BATTLE_CFG["maxPets"]: self.picked.append(p)
        else: self.toast("Tối đa %d pet" % BATTLE_CFG["maxPets"])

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
            self.toast("Hãy chọn ít nhất 1 pet")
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
            if VIEW_RECT.collidepoint(pos) and not self.prep_bar.collidepoint(pos):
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
            self.toast("Hãy đặt ít nhất 1 pet")
            return
        self.mode = "fight"
        self.selected = None
        self.sp_open = False
        self.elapsed, self.dstat = 0.0, {p.name: 0 for p in self.fighters}
        self.banner, self.banner_t = "Sẵn sàng!", 2.0
        for p in self.fighters:
            self.reset_fighter(p)
            self.cancel_move(p)
        self.wave, self.spawned, self.spawn_t, self.rest = 0, 0, 0.5, 0.0
        self.enemies, self.projs, self.floats = [], [], []
        self.kills = 0
        self.touch.reset()

    def end_fight(self, win):
        rows, gain = [], 0
        for p in self.fighters:
            gain = LEVEL_CFG["expKill"] * self.kills
            gain += LEVEL_CFG["expWin"] if win else 0
            if not win: gain = int(round(gain * LEVEL_CFG["expLose"]))
            up = p.add_exp(gain)
            need = pet_exp_need(p.lv) if p.lv < LEVEL_CFG["max"] else 0
            rows.append({"name": p.name, "dmg": round(self.dstat.get(p.name, 0)), "dead": p.hp <= 0, "hp": round(p.hp),
                         "max": round(p.maxhp), "from": p.lv - up, "to": p.lv, "exp": p.exp, "need": need})
        self.sp_open = False
        self.result = {"win": win, "rows": rows, "gain": gain, "kills": self.kills,
                       "total": sum(w["count"] for w in BATTLE_CFG["waves"]), "time": self.elapsed,
                       "alive": sum(1 for p in self.fighters if p.hp > 0)}
        self.mode = "result"
        self.persist()

    def restore_pets(self):
        """Thoát trận / chuẩn bị: trả pet về map và vị trí trước đó."""
        for p, (m, x, y) in self.prev.items():
            p.placed = True
            if m is None:
                p.map = None
            else:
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
        self.banner_t = max(0, self.banner_t - dt)
        self.save_t += dt
        if self.save_t >= 10:   # tự lưu: trên web đóng tab không phát sự kiện thoát
            self.save_t = 0.0
            if self.mode in ("free", "pick"):
                self.persist()
        self.touch.on = ((self.mode == "fight" and not self.sp_open)
                         or (self.mode == "free" and not self.overview and not self.menu["open"]))
        self.touch.show_jump = self.mode in ("free", "fight")
        self.touch.show_atk = self.mode == "fight"
        if self.mode == "fight":
            if self.sp_open:
                return
            dt *= self.speed
            self.elapsed += dt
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
            if p.map is None:      # trong kho
                continue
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
                    if self.spawned == 0:
                        self.banner, self.banner_t = "Đợt %d / %d" % (self.wave + 1, len(cfg["waves"])), 2.0
                    self.enemies.append(Enemy(w["type"], self.wave)); self.spawned += 1
                    self.spawn_t = w["gap"]
            elif not [e for e in self.enemies if not e.dead]:
                self.rest += dt
                if self.rest >= cfg["waveRest"]:
                    self.wave += 1; self.spawned = 0; self.rest = 0; self.spawn_t = 0.3
                    pass
        elif not [e for e in self.enemies if not e.dead]:
            return self.end_fight(True)
        if not alive_pets:
            return self.end_fight(False)
        # thú
        live_en = [e for e in self.enemies if not e.dead]
        for p in self.fighters:
            p.t += dt; p.hurt_t = max(0, p.hurt_t - dt)
            if p.jumping:
                p.z += p.vz * dt; p.vz -= GRAV * dt
                if p.z <= 0: p.z = p.vz = 0; p.jumping = False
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
        for p in self.fighters:
            if p.jumping and p.hp > 0 and p.state != "attack":
                p.set_state("jumpup" if p.vz > 0 else "jumpfall")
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
        self.dstat[src.name] = self.dstat.get(src.name, 0) + min(dmg, max(0, e.hp))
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

    # ---------- vẽ: tiện ích ----------
    def pet_img(self, p, w, h, crop=True):
        """Ảnh đứng yên của pet, cắt lề trong suốt, vừa khít khung w x h (giữ tỉ lệ)."""
        key = ("pi", p.name, int(w), int(h), crop)
        im = self._imgs.get(key)
        if im is None:
            fr = p.frames("idle")
            if not fr:
                return None
            src = fr[0]
            if crop:
                bb = src.get_bounding_rect()
                if bb.w > 0 and bb.h > 0:
                    src = src.subsurface(bb)
            k = min(w / src.get_width(), h / src.get_height())
            im = pygame.transform.smoothscale(src, (max(1, round(src.get_width() * k)), max(1, round(src.get_height() * k))))
            if p.sprite_left:
                im = pygame.transform.flip(im, True, False)
            self._imgs[key] = im
        return im

    def thumb(self, p, h):
        fr = p.frames("idle")
        if not fr:
            return None
        sp = p.spec("idle")
        im = fr[int(self.clock_t * sp.get("fps", 12)) % len(fr)]
        k = h / im.get_height()
        return assets.scaled(im, im.get_width() * k, h, p.sprite_left)

    def map_img(self, mid, w, h):
        return assets.background(map_by_id(mid), (max(1, int(w)), max(1, int(h))))

    def top_btn_rect(self, i):
        sz = round(max(38, min(54, .07 * WIN[1])))
        return pygame.Rect(WIN[0] - 12 - sz * (3 - i) - 8 * (2 - i), 10, sz, sz)

    # ---------- vẽ: cảnh ----------
    def draw_bar(self, a, b, r, k, ox, oy, kind="enemy"):
        ui.stone_bar(self.screen, ox + a * k, oy + b * k, (84 if kind == "pet" else 90) * k, r, kind)

    def draw_pet(self, a, k, ox, oy, small=False):
        scr = self.screen
        ay = a.y; a.y -= a.z
        dead = a.state == "dead"
        alpha = 255 if a.fade < 0.01 else int(255 * (1 - a.fade))
        a.draw(scr, k, ox, oy, loop=not dead, alpha=alpha, tint=(90, 50, 50) if a.hurt_t > 0 else None,
               glow=a is self.selected and not dead)
        a.y = ay
        if small:
            return
        if self.mode == "fight" and not dead:
            self.draw_bar(a.x, a.y - a.h - 8, a.hp / a.maxhp, k, ox, oy, "pet")

    def draw_dest(self, x, y, k, ox, oy):
        """Vòng tròn đánh dấu chỗ pet đang đi tới (nhấp nháy nhẹ)."""
        t = self.clock_t * 3.0
        for i, (rw, a) in enumerate(((34, 255), (20, 200))):
            pulse = 1 + .12 * math.sin(t + i)
            w, h = rw * 2 * k * pulse, rw * .9 * k * pulse
            r = pygame.Rect(0, 0, max(6, w), max(4, h)); r.center = (ox + x * k, oy + y * k)
            sf = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.ellipse(sf, (0, 0, 0, a // 2), sf.get_rect(), 6)
            pygame.draw.ellipse(sf, (255, 236, 120, a), sf.get_rect().inflate(-2, -2), 4)
            self.screen.blit(sf, r.topleft)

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
                items += [(y, kind, obj) for y, kind, obj in T.view_items(cx0, cy0, VW, VH)]
        else:
            mdef = map_by_id(mid)
            scr.blit(assets.background(mdef, (round(CW * k), round(CH * k))), (ox, oy))
            items += [(p.y, 0, p) for p in pets]
        if fight_here:
            items += [(e.y, 1, e) for e in self.enemies]
        if not overview:
            for p in pets:
                if p.mark and p.tx is not None:
                    self.draw_dest(p.tx, p.ty, k, ox, oy)
        for y, kind, obj in sorted(items, key=lambda t: t[0]):
            if kind == 0:
                self.draw_pet(obj, k, ox, oy, small=overview)
            elif kind == 1:
                obj.draw(scr, k, ox, oy, loop=not obj.dead, alpha=int(255 * max(0, obj.fade)))
                if not obj.dead and not overview:
                    self.draw_bar(obj.x, obj.y - obj.h - 8, obj.hp / obj.maxhp, k, ox, oy, "enemy")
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
            ff = ui.font(max(13, 26 * k))
            for f in self.floats:
                a = max(0.0, min(1.0, f[4] / .8 * 1.6))
                im = ff.render(f[3], f[5])
                ol = ff.render(f[3], (0, 0, 0))
                for im2, dx, dy in ((ol, -2, -2), (ol, 2, -2), (ol, -2, 2), (ol, 2, 2), (im, 0, 0)):
                    im2 = im2.copy(); im2.set_alpha(int(255 * a))
                    scr.blit(im2, (ox + f[0] * k - im.get_width() / 2 + dx, oy + f[2] * k + dy))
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
        f = ui.font(15)
        for i, m in enumerate(MAPS):
            c, r = i % cols, i // cols
            rect = pygame.Rect(round(pad + c * (aw + gap)), round(BAR_H + pad + r * (ah + gap)), round(aw), round(ah))
            WW, WH = self.world_size(m["id"])
            k = min(rect.w / WW, rect.h / WH)
            ox, oy = rect.x + (rect.w - WW * k) / 2, rect.y + (rect.h - WH * k) / 2
            pygame.draw.rect(scr, (16, 32, 10), rect)
            self.draw_scene(m["id"], k, ox, oy, clip=rect, overview=True)
            cur = m["id"] == self.mid
            pygame.draw.rect(scr, (255, 213, 74) if cur else (43, 22, 10), rect, 4 if cur else 3, border_radius=4)
            lab = "%s · %d pet" % (m["name"], len(self.pets_on(m["id"])))
            lw = f.width(lab) + 24
            lr = pygame.Rect(rect.x + 6, rect.y + 6, lw, 26)
            ui.box(scr, lr, ui.hexc("#b8702f"), ui.hexc("#7a4420"), ui.hexc("#2b160a"), 2, 8)
            ui.text(scr, lab, f, ui.hexc("#fff1d6"), lr.center, "center")
            self.ov_tiles.append({"id": m["id"], "rect": rect, "k": k, "ox": ox, "oy": oy, "lw": lw + 6})

    # ---------- vẽ: tổng ----------
    def draw(self):
        scr = self.screen
        scr.fill(ui.hexc("#2f5a1c")[:3])
        self.buttons = []
        self.top_buttons = []
        if self.mode == "free" and self.overview:
            self.draw_overview()
        else:
            mid = self.scene_mid()
            ox, oy = self.offs()
            self.draw_scene(mid, S, ox, oy, clip=VIEW_RECT)
        m = self.mode
        if m == "free":
            self.draw_free_ui()
        elif m == "pick":
            self.draw_pick()
        elif m == "prep":
            self.draw_prep()
        elif m == "fight":
            self.draw_hud()
        elif m == "result":
            self.draw_result()
        self.touch.draw(scr, None, self.move_vec() if self.touch.joy_id is None else (0, 0))
        if m == "free":
            self.draw_open_btn()
            self.draw_menu()
            for i, (ic, tab) in enumerate((("paw", "pets"), ("map", "maps"), ("gear", "settings"))):
                r = self.top_btn_rect(i)
                ui.wood_icon_btn(scr, r, ic, on=self.menu["open"] and self.menu["tab"] == tab)
                self.top_buttons.append((r, lambda t=tab: self.menu_tab(t)))
        elif m == "fight":
            self.draw_fight_settings()
        if self.banner_t > 0:
            ui.text(scr, self.banner, ui.font(54), (255, 255, 255), (WIN[0] // 2, WIN[1] * .30), "center", shadow=((0, 0, 0, 170), 4))
        if self.toast_t > 0:
            f = ui.font(16)
            w = f.width(self.toast_msg) + 48
            r = pygame.Rect(0, 0, w, 42); r.midtop = (WIN[0] // 2, round(WIN[1] * .15))
            a = int(255 * min(1.0, self.toast_t / .3))
            s = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(s, (0, 0, 0, int(217 * a / 255)), s.get_rect(), border_radius=21)
            pygame.draw.rect(s, (255, 255, 255, int(85 * a / 255)), s.get_rect(), 2, border_radius=21)
            s.blit(f.render(self.toast_msg, (255, 255, 255)), f.render(self.toast_msg, (255, 255, 255)).get_rect(center=s.get_rect().center))
            scr.blit(s, r.topleft)

    def draw_open_btn(self):
        r = pygame.Rect(0, 0, 128, 43)
        r.bottomright = (WIN[0] - 16, WIN[1] - 16)
        ui.pill(self.screen, r, ui.hexc("#ff7a45")[:3], ui.hexc("#d9361b")[:3], "", ui.font(16))
        ui.icon_text(self.screen, "swords", "Vào trận", ui.font(16), (255, 255, 255), r.center, 5)
        self.buttons.append((r, self.start_pick))

    def draw_free_ui(self):
        pass

    # ---------- vẽ: menu khung gỗ ----------
    def menu_open_set(self, on):
        self.menu["open"] = bool(on)
        self.menu_dirty = True

    def menu_tab(self, tab):
        mn = self.menu
        if mn["open"] and mn["tab"] == tab:
            mn["open"] = False
        else:
            mn["open"], mn["tab"] = True, tab
        self.menu_dirty = True
        self.touch.reset()

    def menu_geom(self):
        W, H = WIN
        pad = max(54, min(70, .095 * H))
        em = max(8, min(18, (H - pad - 8) / 36.2, W * .96 / 80))
        fw = min(80 * em, W * .97)
        fh = fw * 841 / 1870
        avail = H - pad - .015 * W
        fx = (W - fw) / 2
        fy = pad + (avail - fh) / 2
        return em, pygame.Rect(round(fx), round(fy), round(fw), round(fh))

    def draw_menu(self):
        mn = self.menu
        if not mn["open"]:
            return
        if self.menu_dirty or self.menu_cache is None:
            self.menu_cache = self.build_menu()
            self.menu_dirty = False
        self.screen.blit(self.menu_cache, (0, 0))

    def build_menu(self):
        em, fr = self.menu_geom()
        W, H = WIN
        out = pygame.Surface(WIN, pygame.SRCALPHA)
        out.fill((0, 0, 0, 128))
        fs = pygame.Surface(fr.size, pygame.SRCALPHA)
        fw, fh = fr.size
        hits = []     # (rect trong khung, fn)
        mn = self.menu
        F = lambda k, bold=True: ui.font(em * k, bold)
        wood = lambda r: self._panel_bg(fs, r, em)
        lp = pygame.Rect(round(.0578 * fw - .3 * em), round(.1546 * fh - .3 * em), round(.567 * fw + .6 * em), round(.732 * fh + .6 * em))
        dp = pygame.Rect(round(.6813 * fw - .3 * em), lp.y, round(.261 * fw + .6 * em), lp.h)
        wood(lp); wood(dp)
        cream = ui.hexc("#fff1d6")
        tab = mn["tab"]

        def filters(opts, key, panel):
            x = panel.x + 1.1 * em
            w = panel.w - 2.2 * em
            gap = .5 * em
            bw = (w - gap * (len(opts) - 1)) / len(opts)
            y = panel.y + 1 * em
            for i, (k, t) in enumerate(opts):
                r = pygame.Rect(round(x + i * (bw + gap)), round(y), round(bw), round(2.4 * em))
                on = mn[key] == k
                if on:
                    ui.box(fs, r, ui.hexc("#f4b043"), ui.hexc("#d9801c"), ui.hexc("#7a4010"), max(2, round(.2 * em)), .35 * em, hi=.12 * em)
                else:
                    ui.box(fs, r, ui.hexc("#b0692f"), ui.hexc("#7a4420"), ui.hexc("#2b160a"), max(2, round(.2 * em)), .35 * em, hi=.12 * em)
                ui.text(fs, t, F(1), (255, 255, 255) if on else cream, r.center, "center")
                hits.append((r, lambda k=k: self._menu_set(key, k)))
            return pygame.Rect(round(x), round(y + 2.4 * em + .6 * em), round(w), 0)

        def grid(panel, y0, cards, sel, per_row=6):
            x = panel.x + 1.1 * em
            w = panel.w - 2.2 * em
            g = pygame.Rect(round(x), round(y0), round(w), round(20.2 * em))
            pygame.draw.rect(fs, ui.hexc("#2b160a"), g, border_radius=round(.4 * em))
            inner = g.inflate(-.4 * em, -.4 * em)
            fs.blit(ui.grad(inner.w, inner.h, ui.hexc("#4a2812"), ui.hexc("#4a2812"), round(.3 * em)), inner.topleft)
            self._stripes(fs, inner, .12 * em, 3 * em, 38)
            if not cards:
                ui.text(fs, "Không có mục nào", F(1, False), (255, 241, 214), inner.center, "center")
                return g
            cx0 = inner.x + .5 * em
            cwid = (inner.w - 1 * em - (per_row - 1) * .6 * em) / per_row
            old = fs.get_clip(); fs.set_clip(inner)
            for i, c in enumerate(cards):
                r = pygame.Rect(round(cx0 + (i % per_row) * (cwid + .6 * em)), round(inner.y + 1 * em + (i // per_row) * (5.6 + .8) * em), round(cwid), round(5.6 * em))
                c(r, sel)
            fs.set_clip(old)
            return g

        def card_bg(r, placed, selected):
            bw = max(2, round(.2 * em))
            if selected:
                pygame.draw.rect(fs, ui.hexc("#ffd54a", 150), r.inflate(.3 * em, .3 * em), border_radius=round(.5 * em))
            top, bot = (ui.hexc("#ecae48"), ui.hexc("#c27a2a")) if placed else (ui.hexc("#b8702f"), ui.hexc("#8a4d22"))
            ui.box(fs, r, top, bot, ui.hexc("#ffd54a") if selected else ui.hexc("#2b160a"), bw, .4 * em, hi=.12 * em)

        if tab == "pets":
            vis = [(i, p) for i, p in enumerate(self.pets) if mn["fp"] == "all" or (mn["fp"] == "placed") == (p.map is not None)]
            if mn["pet"] is None or mn["pet"] >= len(self.pets):
                mn["pet"] = vis[0][0] if vis else (0 if self.pets else None)
            filters([("all", "TẤT CẢ"), ("placed", "ĐANG THẢ"), ("stash", "TRONG KHO")], "fp", lp)

            def mk(i, p):
                def c(r, sel):
                    card_bg(r, p.map is not None, mn["pet"] == i)
                    im = self.pet_img(p, r.w - .8 * em, r.h - 2.1 * em)
                    if im:
                        fs.blit(im, im.get_rect(center=(r.centerx, r.y + .35 * em + (r.h - 2.1 * em) / 2 + .1 * em)))
                    ui.text(fs, p.name, F(.75), cream, (r.centerx, r.bottom - 1.15 * em), "center")
                    ui.text(fs, "Lv %d" % p.lv, F(.6, False), (255, 224, 138), (r.centerx, r.bottom - .55 * em), "center")
                    hits.append((r, lambda i=i: self._menu_set("pet", i)))
                return c
            g = grid(lp, lp.y + 1 * em + 2.4 * em + .6 * em, [mk(i, p) for i, p in vis], None)
            placed = sum(1 for p in self.pets if p.map is not None)
            ui.text(fs, "Đang thả: %d/%d" % (placed, len(self.pets)), F(.85, False), cream, (lp.centerx, g.bottom + .5 * em + .6 * em), "center")
            self._detail_pet(fs, dp, em, F, hits, cream)
        elif tab == "maps":
            filters([("all", "TẤT CẢ"), ("pets", "CÓ PET"), ("empty", "TRỐNG")], "fm", lp)
            cnt = lambda mid: len(self.pets_on(mid))
            items = []
            if mn["fm"] == "all":
                items.append("__all")
            for m in MAPS:
                n = cnt(m["id"])
                if mn["fm"] == "all" or (mn["fm"] == "pets") == (n > 0):
                    items.append(m["id"])
            if mn["map"] is None or (mn["map"] != "__all" and not map_by_id(mn["map"])):
                mn["map"] = "__all" if self.overview else self.mid

            def mk(mid):
                def c(r, sel):
                    allm = mid == "__all"
                    on = self.overview if allm else (not self.overview and mid == self.mid)
                    card_bg(r, on, mn["map"] == mid)
                    th = pygame.Rect(0, 0, round(3.2 * em * 1.6), round(3.2 * em)); th.midtop = (r.centerx, r.y + 1.0 * em)
                    pygame.draw.rect(fs, ui.hexc("#2b160a"), th.inflate(.24 * em, .24 * em))
                    if allm:
                        self._mosaic(fs, th)
                    else:
                        fs.blit(self.map_img(mid, th.w, th.h), th.topleft)
                    bt = ("ĐANG XEM" if on else "TOÀN CẢNH") if allm else ("ĐANG XEM" if on else "ĐÃ MỞ")
                    self._badge(fs, (r.centerx, r.y - .1 * em), bt, em, on)
                    num = sum(1 for p in self.pets if p.map) if allm else cnt(mid)
                    ui.text(fs, "%d pet" % num, F(.72, False), cream, (r.centerx, r.bottom - .6 * em), "center")
                    hits.append((r, lambda mid=mid: self._menu_set("map", mid)))
                return c
            g = grid(lp, lp.y + 1 * em + 2.4 * em + .6 * em, [mk(x) for x in items], None)
            ui.text(fs, "Số map: %d" % len(MAPS), F(.85, False), cream, (lp.centerx, g.bottom + 1.1 * em), "center")
            self._detail_map(fs, dp, em, F, hits, cream)
        else:
            row = pygame.Rect(lp.x + 1.1 * em, lp.y + 1 * em, lp.w - 2.2 * em, 2.4 * em)
            ui.text(fs, "Toàn màn hình", F(1.1), cream, row.midleft, "midleft")
            b = pygame.Rect(0, 0, round(9.6 * em), round(2.5 * em)); b.midright = row.midright
            self._gm_btn(fs, b, "BẬT / TẮT", "green", em)
            hits.append((b, self.toggle_fullscreen))
            ui.text(fs, "ĐIỀU KHIỂN", F(1.7), cream, (dp.x + .9 * em, dp.y + 1 * em), "topleft")
            d = pygame.Rect(dp.x + .9 * em, dp.y + 1 * em + 2.3 * em, dp.w - 1.8 * em, 8.5 * em)
            self._desc_box(fs, d, em)
            f = F(.9, False)
            y = d.y + .5 * em
            for ic, ln in (("", "WASD / mũi tên: đi · Enter: đánh · Space: nhảy"),
                           ("", "Bấm pet để chọn, bấm chỗ trống để pet đi tới đó.")):
                for l in ui.wrap(ln, f, d.w - 1.4 * em):
                    ui.text(fs, l, f, cream, (d.x + .7 * em, y), "topleft")
                    y += 1.5 * em
        # khung gỗ + tiêu đề
        frame = assets.load_image("assets/ui/menu-frame.webp")
        if frame:
            key = ("frame", fr.w, fr.h)
            sc = self._imgs.get(key)
            if sc is None:
                sc = pygame.transform.smoothscale(frame, fr.size)
                self._imgs[key] = sc
            fs.blit(sc, (0, 0))
        titles = {"pets": "DANH SÁCH PET", "maps": "DANH SÁCH MAP", "settings": "CÀI ĐẶT"}
        ui.text(fs, titles[tab], F(1.7), ui.hexc("#fff6dc"), (round(.345 * fw + .311 * fw / 2), round(.017 * fh + .108 * fh / 2)),
                "center", outline=ui.hexc("#3a1d0c"), ow=max(1, round(.07 * em)))
        out.blit(fs, fr.topleft)
        self.menu_hits = [(r.move(fr.topleft), fn) for r, fn in hits]
        self.menu_frame = fr
        self.menu_close = pygame.Rect(0, 0, round(4.4 * em), round(4.4 * em))
        self.menu_close.center = (fr.right - round(.035 * fw), fr.y + round(.08 * fh))
        return out

    def _panel_bg(self, fs, r, em):
        fs.blit(ui.grad(r.w, r.h, ui.hexc("#7a4a22"), ui.hexc("#5a3216")), r.topleft)
        self._stripes(fs, r, .14 * em, 3.2 * em, 33)

    def _stripes(self, fs, r, sw, period, alpha):
        s = pygame.Surface((max(1, round(sw)), r.h), pygame.SRCALPHA)
        s.fill((0, 0, 0, alpha))
        x = 0.0
        while x < r.w:
            fs.blit(s, (r.x + round(x), r.y))
            x += period

    def _menu_set(self, k, v):
        self.menu[k] = v
        self.menu_dirty = True

    def _badge(self, fs, c, label, em, ok):
        f = ui.font(em * .68)
        w = f.width(label) + 1.4 * em
        r = pygame.Rect(0, 0, round(w), round(1.5 * em)); r.center = c
        pygame.draw.rect(fs, ui.hexc("#14210c"), r, border_radius=r.h // 2)
        pygame.draw.rect(fs, ui.hexc("#5cb82e") if ok else ui.hexc("#5c7490"), r.inflate(-3, -3), border_radius=r.h // 2)
        ui.text(fs, label, f, (255, 255, 255) if ok else ui.hexc("#e8f0ff"), r.center, "center")

    def _mosaic(self, fs, th):
        n = len(MAPS)
        cols = 1 if n <= 1 else 2 if n <= 4 else 3
        rows = math.ceil(n / cols)
        cw, ch = th.w / cols, th.h / rows
        old = fs.get_clip(); fs.set_clip(th)
        for i, m in enumerate(MAPS):
            r = pygame.Rect(round(th.x + (i % cols) * cw), round(th.y + (i // cols) * ch), round(cw) - 1, round(ch) - 1)
            fs.blit(self.map_img(m["id"], r.w, r.h), r.topleft)
        fs.set_clip(old)

    def _desc_box(self, fs, r, em):
        pygame.draw.rect(fs, ui.hexc("#2b160a"), r, border_radius=round(.4 * em))
        inner = r.inflate(-.3 * em, -.3 * em)
        fs.blit(ui.grad(inner.w, inner.h, ui.hexc("#3f2010"), ui.hexc("#3f2010"), round(.3 * em)), inner.topleft)

    def _gm_btn(self, fs, r, label, kind, em, sub=None, disabled=False):
        top, bot = (ui.hexc("#ee5b3d"), ui.hexc("#b5301a")) if kind == "red" else (ui.hexc("#7bd94a"), ui.hexc("#3f9c1f"))
        if disabled:
            top, bot = tuple(int(c * .45 + 40) for c in top[:3]) + (255,), tuple(int(c * .45 + 40) for c in bot[:3]) + (255,)
        rr = r.move(0, round(.12 * em))
        pygame.draw.rect(fs, (0, 0, 0, 130), rr, border_radius=round(.4 * em))
        ui.box(fs, r, top, bot, ui.hexc("#1c1008"), max(2, round(.2 * em)), .4 * em, hi=.15 * em)
        col = (200, 190, 180) if disabled else (255, 255, 255)
        if sub:
            ui.text(fs, label, ui.font(em * 1.05), col, (r.centerx, r.centery - .5 * em), "center", shadow=((0, 0, 0, 130), 1))
            ui.text(fs, sub, ui.font(em * .65), col, (r.centerx, r.centery + .95 * em), "center")
        else:
            ui.text(fs, label, ui.font(em * 1.05), col, r.center, "center", shadow=((0, 0, 0, 130), 1))

    def _detail_pet(self, fs, dp, em, F, hits, cream):
        mn = self.menu
        if mn["pet"] is None:
            ui.text(fs, "Chưa có pet", F(1, False), cream, dp.center, "center")
            return
        p = self.pets[mn["pet"]]
        x, w = dp.x + .9 * em, dp.w - 1.8 * em
        y = dp.y + 1 * em
        prev = pygame.Rect(round(x), round(y), round(w), round(8.6 * em))
        pygame.draw.rect(fs, ui.hexc("#2b160a"), prev.inflate(.3 * em, .3 * em), border_radius=round(.65 * em))
        pygame.draw.rect(fs, ui.hexc("#5a3516"), prev, border_radius=round(.5 * em))
        inn = prev.inflate(-.6 * em, -.6 * em)
        sky = round(inn.h * .58)
        fs.blit(ui.grad(inn.w, sky, ui.hexc("#9ed0ff"), ui.hexc("#9ed0ff"), 0), inn.topleft)
        fs.blit(ui.grad(inn.w, inn.h - sky, ui.hexc("#6fb83c"), ui.hexc("#6fb83c"), 0), (inn.x, inn.y + sky))
        im = self.pet_img(p, inn.w * .9, inn.h * .92)
        if im:
            fs.blit(im, im.get_rect(center=inn.center))
        y = prev.bottom + .6 * em
        f = F(1.7)
        nm = p.name.upper()
        r = ui.text(fs, nm, f, cream, (x, y), "topleft")
        lv = "Lv %d" % p.lv
        lf = F(.85)
        pr = pygame.Rect(r.right + .5 * em, r.centery - .8 * em, lf.width(lv) + 1.1 * em, 1.6 * em)
        pygame.draw.rect(fs, ui.hexc("#2b160a"), pr, border_radius=pr.h // 2)
        pygame.draw.rect(fs, ui.hexc("#f4b043"), pr.inflate(-3, -3), border_radius=pr.h // 2)
        ui.text(fs, lv, lf, ui.hexc("#3a1d0c"), pr.center, "center")
        y += f.height() * 1.0 + .35 * em
        need = pet_exp_need(p.lv) if p.lv < LEVEL_CFG["max"] else 0
        eb = pygame.Rect(round(x), round(y), round(w), round(1.3 * em))
        pygame.draw.rect(fs, ui.hexc("#2b160a"), eb, border_radius=eb.h // 2)
        ei = eb.inflate(-.3 * em, -.3 * em)
        pygame.draw.rect(fs, ui.hexc("#2a160a"), ei, border_radius=ei.h // 2)
        fw = ei.w if not need else round(ei.w * min(1, p.exp / need))
        if fw > 0:
            old = fs.get_clip(); fs.set_clip(pygame.Rect(ei.x, ei.y, fw, ei.h))
            fs.blit(ui.grad(ei.w, ei.h, ui.hexc("#7be04a"), ui.hexc("#3d9a1e"), ei.h // 2), ei.topleft)
            fs.set_clip(old)
        ui.text(fs, ("EXP %d / %d" % (p.exp, need)) if need else "CẤP TỐI ĐA", F(.72), (255, 255, 255), ei.center, "center", shadow=((0, 0, 0, 255), 1))
        y = eb.bottom + .5 * em
        spd = round(p.d.get("speedMul", 1), 2)
        chips = [("heart", "HP %d" % round(p.maxhp)), ("swords", "ATK %d" % round(p.dmg)), ("shoe", "Tốc độ ×%g" % spd)]
        cw = (w - .8 * em) / 3
        for i, (ic, t) in enumerate(chips):
            r = pygame.Rect(round(x + i * (cw + .4 * em)), round(y), round(cw), round(2.0 * em))
            ui.box(fs, r, ui.hexc("#3f2010"), ui.hexc("#3f2010"), ui.hexc("#2b160a"), max(2, round(.15 * em)), .4 * em)
            ui.icon_text(fs, ic, t, F(.8), cream, r.center, 3, ih=round(.85 * em))
        y = r.bottom + .5 * em
        btn_h = round(3.4 * em)
        ab = dp.bottom - .8 * em - btn_h
        d = pygame.Rect(round(x), round(y), round(w), round(ab - .6 * em - y))
        self._desc_box(fs, d, em)
        if p.map is None:
            place = "Đang ở trong kho"
        elif p.map == self.mid:
            place = "Đang thả ở map này (%s)" % map_by_id(p.map)["name"]
        else:
            place = "Đang thả ở %s" % map_by_id(p.map)["name"]
        f = F(.9, False)
        ic = ui.icon("pin", round(.95 * em))
        ty = d.y + .5 * em
        if ic:
            fs.blit(ic, (d.x + .7 * em, ty + .15 * em))
        for k, l in enumerate(ui.wrap(place, f, d.w - 3.4 * em)):
            ui.text(fs, l, f, cream, (d.x + (1.85 * em if k == 0 else .7 * em), ty), "topleft")
            ty += 1.5 * em
        bw = (w - .6 * em) / 2
        r1 = pygame.Rect(round(x), round(ab), round(bw), btn_h)
        r2 = pygame.Rect(round(x + bw + .6 * em), round(ab), round(bw), btn_h)
        self._gm_btn(fs, r1, "THU HỒI", "red", em, disabled=p.map is None)
        if p.map is not None:
            hits.append((r1, lambda p=p: self.pet_recall(p)))
        here = p.map == self.mid and not self.overview
        if here:
            self._gm_btn(fs, r2, "CHỌN PET", "green", em, "Điều khiển")
            hits.append((r2, lambda p=p: self.pet_select(p)))
        else:
            self._gm_btn(fs, r2, "THẢ VÀO MAP", "green", em, map_by_id(self.mid)["name"])
            hits.append((r2, lambda p=p: self.pet_place(p)))

    def _detail_map(self, fs, dp, em, F, hits, cream):
        mn = self.menu
        x, w = dp.x + .9 * em, dp.w - 1.8 * em
        y = dp.y + 1 * em
        prev = pygame.Rect(round(x), round(y), round(w), round(8.6 * em))
        pygame.draw.rect(fs, ui.hexc("#2b160a"), prev.inflate(.3 * em, .3 * em), border_radius=round(.65 * em))
        pygame.draw.rect(fs, ui.hexc("#5a3516"), prev, border_radius=round(.5 * em))
        inn = prev.inflate(-.6 * em, -.6 * em)
        allm = mn["map"] == "__all"
        if allm:
            self._mosaic(fs, inn)
        else:
            fs.blit(self.map_img(mn["map"], inn.w, inn.h), inn.topleft)
        y = prev.bottom + .6 * em
        f = F(1.7)
        ui.text(fs, "XEM TOÀN BỘ MAP" if allm else map_by_id(mn["map"])["name"].upper(), f, cream, (x, y), "topleft")
        y += f.height() + .35 * em
        btn_h = round(2.9 * em)
        ab = dp.bottom - .8 * em - btn_h
        d = pygame.Rect(round(x), round(y), round(w), round(ab - .6 * em - y))
        self._desc_box(fs, d, em)
        f = F(.9, False)
        ty = d.y + .5 * em
        fo = F(.9)
        npet = sum(1 for p in self.pets if p.map)
        if allm:
            lines = [("paw", "Pet đang thả: ", "%d" % npet), (None, "Xem mọi map cùng lúc, bấm nhãn tên map để vào map đó.", None)]
        else:
            mid = mn["map"]
            on = not self.overview and mid == self.mid
            foes = ", ".join(dict.fromkeys(ENEMY_TYPES[wv["type"]].get("name", wv["type"]) for wv in BATTLE_CFG["waves"]))
            lines = [("map", "Trạng thái: ", "Đang xem" if on else "Sẵn sàng"), ("paw", "Pet đang thả: ", "%d" % len(self.pets_on(mid))),
                     ("alien", "Quái vật: ", foes if mid == self.battle_mid() else "Chưa có")]
        fb = F(.9)
        for ic, l, val in lines:
            x0 = d.x + .7 * em
            if ic:
                im = ui.icon(ic, round(.95 * em))
                if im:
                    fs.blit(im, (x0, ty + .15 * em))
                x0 += 1.5 * em
            if val is None:
                for l2 in ui.wrap(l, f, d.w - (x0 - d.x) - .7 * em):
                    ui.text(fs, l2, f, cream, (x0, ty), "topleft")
                    ty += 1.5 * em
            else:
                r = ui.text(fs, l, f, cream, (x0, ty), "topleft")
                ui.text(fs, val, fb, (255, 255, 255), (r.right, ty), "topleft")
                ty += 1.5 * em
            if ic == "paw" and not allm:
                mini = [p for p in self.pets_on(mn["map"])][:6]
                for k, p in enumerate(mini):
                    im = self.pet_img(p, 1.8 * em, 1.8 * em)
                    if im:
                        fs.blit(im, im.get_rect(center=(d.x + .7 * em + 1.5 * em + (k + .5) * 1.9 * em - 1.5 * em, ty + .9 * em)))
                if mini:
                    ty += 2.0 * em
        r2 = pygame.Rect(0, round(ab), 0, btn_h)
        if allm:
            r2.x, r2.w = round(x), round(w)
            self._gm_btn(fs, r2, "ĐANG XEM" if self.overview else "XEM TOÀN CẢNH", "green", em, disabled=self.overview)
            if not self.overview:
                hits.append((r2, self.menu_overview))
        else:
            mid = mn["map"]
            bw = (w - .6 * em) / 2
            if mid == self.battle_mid():
                r1 = pygame.Rect(round(x), round(ab), round(bw), btn_h)
                self._gm_btn(fs, r1, "VÀO TRẬN", "red", em)
                hits.append((r1, self.start_pick))
                r2.x, r2.w = round(x + bw + .6 * em), round(bw)
            else:
                r2.x, r2.w = round(x), round(w)
            self._gm_btn(fs, r2, "XEM MAP", "green", em)
            hits.append((r2, lambda mid=mid: self.menu_view_map(mid)))

    # ---------- hành động trong menu ----------
    def pet_recall(self, p):
        p.map = None
        p.tx = p.ty = None
        p.path = p.dest = None
        if self.selected is p:
            self.selected = None
        self.persist()
        self.toast("%s đã về kho" % p.name)
        self.menu_dirty = True

    def pet_place(self, p):
        self.place_pet(p, self.mid)
        p.set_state("idle")
        self.persist()
        self.toast("%s đã vào %s" % (p.name, MAPS[self.map_i]["name"]))
        self.menu_dirty = True

    def pet_select(self, p):
        self.selected = p
        self.cancel_move(p)
        self.menu_open_set(False)

    def menu_overview(self):
        self.overview = True
        self.menu_open_set(False)
        self.card_drag = self.ov_drag = None

    def menu_view_map(self, mid):
        self.overview = False
        self.map_i = next(i for i, m in enumerate(MAPS) if m["id"] == mid)
        self.cam_snap(center_pets=True)
        self.persist()
        self.menu_open_set(False)

    def toggle_fullscreen(self):
        try:
            pygame.display.toggle_fullscreen()
        except Exception as e:
            print("[fullscreen]", e)

    def menu_down(self, pos):
        for r, fn in self.top_buttons:
            if r.collidepoint(pos):
                fn()
                return
        if self.menu_close.collidepoint(pos) or not self.menu_frame.collidepoint(pos):
            self.menu_open_set(False)
            return
        for r, fn in self.menu_hits:
            if r.collidepoint(pos):
                fn()
                return

    # ---------- vẽ: chọn pet ----------
    def draw_pick(self):
        scr = self.screen
        W, H = WIN
        ov = pygame.Surface(WIN, pygame.SRCALPHA); ov.fill((0, 0, 0, 89)); scr.blit(ov, (0, 0))
        n = BATTLE_CFG["maxPets"]
        sw, gap = 58, 4
        bar = pygame.Rect(0, 0, n * sw + (n - 1) * gap + 16, sw + 12 + 6)
        bar.midtop = (W // 2, 6)
        ui.shadow(scr, bar, 10, 110, 4, 4)
        ui.box(scr, bar, ui.hexc("#a85b22"), ui.hexc("#6e3512"), ui.hexc("#5e2f10"), 3, 10)
        self.pick_slots = []
        for i in range(n):
            r = pygame.Rect(bar.x + 8 + i * (sw + gap), bar.y + 9, sw, sw)
            p = self.picked[i] if i < len(self.picked) else None
            if p:
                ui.box(scr, r, ui.hexc("#cfe6b8"), ui.hexc("#cfe6b8"), ui.hexc("#7bd34a"), 2, 6)
                im = self.pet_img(p, 50, 50)
                if im:
                    scr.blit(im, im.get_rect(center=r.center))
                self.buttons.append((r, lambda p=p: self.toggle_pick(p)))
            else:
                rr = ui.rrect
                pygame.draw.rect(scr, ui.hexc("#4a2410"), r, border_radius=6)
                s = pygame.Surface((sw - 4, sw - 4), pygame.SRCALPHA); pygame.draw.rect(s, (0, 0, 0, 64), s.get_rect(), border_radius=4)
                scr.blit(s, (r.x + 2, r.y + 2))
        pw = min(720, round(W * .94))
        panel = pygame.Rect(0, 84, pw, H - 84 - 14)
        panel.centerx = W // 2
        ui.shadow(scr, panel, 14, 110, 8, 6)
        ui.box(scr, panel, ui.hexc("#8a4a1c"), ui.hexc("#6a3513"), ui.hexc("#c8793a"), 4, 14)
        ui.text(scr, "Chọn pet ra trận %d/%d" % (len(self.picked), n), ui.font(20, False), ui.hexc("#ffe3b0"), (panel.centerx, panel.y + 22), "center")
        g = pygame.Rect(panel.x + 18, panel.y + 42, panel.w - 36, panel.h - 42 - 62)
        s = pygame.Surface(g.size, pygame.SRCALPHA); pygame.draw.rect(s, (61, 31, 12, 153), s.get_rect(), border_radius=8); scr.blit(s, g.topleft)
        self.cards = []
        inner = g.inflate(-16, -16)
        cols = max(1, int((inner.w + 6) // (74 + 6)))
        cw = (inner.w - 6 * (cols - 1)) / cols
        for i, p in enumerate(self.pets):
            r = pygame.Rect(round(inner.x + (i % cols) * (cw + 6)), inner.y + (i // cols) * (84 + 6), round(cw), 84)
            on = p in self.picked
            card = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(card, ui.hexc("#cfe6b8"), card.get_rect(), border_radius=6)
            im = self.pet_img(p, 56, 56)
            if im:
                card.blit(im, im.get_rect(center=(r.w // 2, 34)))
            ui.text(card, p.name, ui.font(11), ui.hexc("#2b3d1c"), (r.w // 2, 72), "center")
            if on:
                card.set_alpha(102)
                pygame.draw.rect(card, ui.hexc("#7bd34a"), card.get_rect(), 2, border_radius=6)
            scr.blit(card, r.topleft)
            self.cards.append((p, r))
        by = panel.bottom - 12 - 42
        bs = ui.font(18)
        # canh giữa 2 nút
        ws = [bs.width(l) + 58 for l in ("Bắt đầu", "Hủy")]
        x = panel.centerx - (sum(ws) + 14) // 2
        for (lab, fn), wv in zip((("Bắt đầu", self.start_prep), ("Hủy", self.pick_cancel)), ws):
            r = pygame.Rect(x, by, wv, 42)
            ui.box(scr, r, ui.hexc("#b8651f"), ui.hexc("#8a4a1c"), ui.hexc("#c8793a"), 3, 8)
            ui.text(scr, lab, bs, ui.hexc("#ffd08a"), r.center, "center")
            self.buttons.append((r, fn))
            x += wv + 14

    def pick_cancel(self):
        self.mode = "free"
        self.cam_snap(center_pets=True)

    # ---------- vẽ: chuẩn bị ----------
    def draw_prep(self):
        scr = self.screen
        W, H = WIN
        cards = self.picked
        n = len(cards)
        f14, f11, f12 = ui.font(14), ui.font(11), ui.font(12, False)
        cw, cg = 68, 8
        list_w = n * cw + max(0, n - 1) * cg
        tw = 285
        btn_go, btn_q = 86, 78
        total = tw + 12 + list_w + 12 + btn_go + 12 + btn_q + 28
        bar = pygame.Rect(0, 0, min(round(W * .96), total), 107)
        bar.midbottom = (W // 2, H - 12)
        ui.shadow(scr, bar, 16, 130, 6, 8)
        s = pygame.Surface(bar.size, pygame.SRCALPHA); pygame.draw.rect(s, (20, 28, 16, 230), s.get_rect(), border_radius=16); scr.blit(s, bar.topleft)
        x = bar.x + 14
        ui.icon_text(scr, "swords", "Chuẩn bị", f14, ui.hexc("#eaf6d4"), (x + 40, bar.centery - 16), 5, ih=15)
        sub = "Kéo thẻ pet vào map · bấm thẻ để thả / thu hồi (%d/%d)" % (self.placed_count(), BATTLE_CFG["maxPets"])
        yy = bar.centery - 4
        for l in ui.wrap(sub, f12, tw - 6):
            im = f12.render(l, ui.hexc("#eaf6d4")); im = im.copy(); im.set_alpha(190)
            scr.blit(im, (x, yy)); yy += 15
        x += tw + 12
        self.prep_cards = []
        for p in cards:
            r = pygame.Rect(x, bar.y + 10, cw, bar.h - 20)
            on = p.placed
            sf = pygame.Surface(r.size, pygame.SRCALPHA)
            pygame.draw.rect(sf, (123, 211, 74, 38) if on else (255, 255, 255, 20), sf.get_rect(), border_radius=12)
            if on:
                pygame.draw.rect(sf, ui.hexc("#7bd34a"), sf.get_rect(), 2, border_radius=12)
            im = self.pet_img(p, 48, 48)
            if im:
                sf.blit(im, im.get_rect(center=(cw // 2, 34)))
            ui.text(sf, p.name, f11, ui.hexc("#eaf6d4"), (cw // 2, r.h - 12), "center")
            if on and p.placed and not self._ready(p):
                pass
            scr.blit(sf, r.topleft)
            self.prep_cards.append((p, r))
            x += cw + cg
        x += 12 - cg
        ok = self.placed_count() > 0
        r = pygame.Rect(x, bar.centery - 21, btn_go, 42)
        ui.pill(scr, r, ui.hexc("#6fd13e")[:3], ui.hexc("#3d9a1e")[:3], "Bắt đầu", ui.font(15), dim=not ok)
        self.buttons.append((r, self.start_fight))
        r = pygame.Rect(x + btn_go + 12, bar.centery - 21, btn_q, 42)
        ui.pill(scr, r, (255, 255, 255), (255, 255, 255), "Thoát", ui.font(15), fill_alpha=38)
        self.buttons.append((r, self.prep_back))
        self.prep_bar = bar
        d = self.card_drag
        if d and d["moved"]:
            im = self.pet_img(d["p"], 72, 72)
            if im:
                g = im.copy(); g.set_alpha(224)
                scr.blit(g, g.get_rect(center=(self.mouse[0], self.mouse[1] - 29)))

    def _ready(self, p):
        return True

    # ---------- vẽ: HUD trận ----------
    def draw_hud(self):
        scr = self.screen
        W = WIN[0]
        waves = BATTLE_CFG["waves"]
        total = sum(w["count"] for w in waves)
        left = total - self.kills
        mine = sum(1 for p in self.fighters if p.hp > 0)
        t = "Đợt %d/%d  ·  Địch còn: %d  ·  Pet: %d/%d" % (min(self.wave + 1, len(waves)), len(waves), left, mine, len(self.fighters))
        f = ui.font(16)
        r = pygame.Rect(0, 14, f.width(t) + 40, 34); r.centerx = W // 2
        ui.shadow(scr, r, 17, 100, 4, 3)
        s = pygame.Surface(r.size, pygame.SRCALPHA); pygame.draw.rect(s, (20, 28, 16, 217), s.get_rect(), border_radius=17); scr.blit(s, r.topleft)
        ui.text(scr, t, f, (255, 255, 255), r.center, "center")
        g = self.top_btn_rect(2)
        ui.wood_icon_btn(scr, g, "gear", on=self.sp_open)
        self.top_buttons.append((g, lambda: setattr(self, "sp_open", not self.sp_open)))
        self.buttons = self.top_buttons + self.buttons

    def draw_fight_settings(self):
        if not self.sp_open:
            return
        scr = self.screen
        W, H = WIN
        ov = pygame.Surface(WIN, pygame.SRCALPHA); ov.fill((0, 0, 0, 128)); scr.blit(ov, (0, 0))
        card = pygame.Rect(0, 0, 360, 206); card.center = (W // 2, H // 2)
        ui.shadow(scr, card, 16, 140, 10, 8)
        ui.box(scr, card, ui.hexc("#8a4a1c"), ui.hexc("#5e2f10"), ui.hexc("#d9a05a"), 3, 16)
        cream = ui.hexc("#fff1d6")
        ui.icon_text(scr, "gear", "Cài đặt", ui.font(22), cream, (card.centerx, card.y + 32), 6, ih=22)
        self.sp_hits = []
        y = card.y + 70
        ui.text(scr, "Tốc độ", ui.font(16), cream, (card.x + 22, y), "midleft")
        x = card.right - 22
        for sp in (4, 2, 1):
            r = pygame.Rect(0, 0, 46, 34); r.midright = (x, y)
            on = self.speed == sp
            pygame.draw.rect(scr, ui.hexc("#a4e27a") if on else ui.hexc("#ffd08a", 85), r, border_radius=10)
            inn = r.inflate(-4, -4)
            sf = pygame.Surface(inn.size, pygame.SRCALPHA)
            pygame.draw.rect(sf, ui.hexc("#4a8a2a") if on else (0, 0, 0, 64), sf.get_rect(), border_radius=8); scr.blit(sf, inn.topleft)
            ui.text(scr, "x%d" % sp, ui.font(15), (255, 255, 255), r.center, "center")
            self.sp_hits.append((r, lambda sp=sp: setattr(self, "speed", sp)))
            x -= 52
        y += 46
        ui.text(scr, "Tự động đánh", ui.font(16), cream, (card.x + 22, y - 6), "midleft")
        ui.text(scr, "pet không được chọn", ui.font(11, False), cream, (card.x + 22, y + 11), "midleft")
        r = pygame.Rect(0, 0, 62, 34); r.midright = (card.right - 22, y)
        pygame.draw.rect(scr, ui.hexc("#a4e27a") if self.auto else ui.hexc("#ffd08a", 85), r, border_radius=10)
        inn = r.inflate(-4, -4)
        sf = pygame.Surface(inn.size, pygame.SRCALPHA)
        pygame.draw.rect(sf, ui.hexc("#4a8a2a") if self.auto else (0, 0, 0, 64), sf.get_rect(), border_radius=8); scr.blit(sf, inn.topleft)
        ui.text(scr, "Bật" if self.auto else "Tắt", ui.font(15), (255, 255, 255), r.center, "center")
        self.sp_hits.append((r, lambda: setattr(self, "auto", not self.auto)))
        y += 48
        bw = (card.w - 44 - 12) // 2
        r1 = pygame.Rect(card.x + 22, y - 18, bw, 38)
        ui.pill(scr, r1, ui.hexc("#6fd13e")[:3], ui.hexc("#3d9a1e")[:3], "Tiếp tục", ui.font(15))
        self.sp_hits.append((r1, lambda: setattr(self, "sp_open", False)))
        r2 = pygame.Rect(card.x + 22 + bw + 12, y - 18, bw, 38)
        ui.pill(scr, r2, ui.hexc("#e0583a")[:3], ui.hexc("#a82a14")[:3], "Thoát trận", ui.font(15))
        self.sp_hits.append((r2, self.quit_fight))

    def quit_fight(self):
        self.sp_open = False
        self.back_free()

    # ---------- vẽ: kết quả ----------
    def draw_result(self):
        scr = self.screen
        W, H = WIN
        ov = pygame.Surface(WIN, pygame.SRCALPHA); ov.fill((0, 0, 0, 140)); scr.blit(ov, (0, 0))
        R = self.result
        rows = R["rows"]
        ch = 24 * 2 + 40 + 12 + 4 * 24 + 12 + 28 * (len(rows) + 1) + 18 + 40
        card = pygame.Rect(0, 0, 440, min(H - 16, ch + 24)); card.center = (W // 2, H // 2)
        ui.shadow(scr, card, 20, 150, 10, 10)
        pygame.draw.rect(scr, ui.hexc("#1b2814"), card, border_radius=20)
        c = ui.hexc("#eaf6d4"); gold = ui.hexc("#ffd54a")
        y = card.y + 24
        ui.icon_text(scr, "trophy" if R["win"] else "skull", "Chiến thắng!" if R["win"] else "Thất bại", ui.font(32), c, (card.centerx, y + 18), 8, ih=32)
        y += 52
        f = ui.font(15)
        mm, ss = int(R["time"] // 60), int(R["time"] % 60)
        for ic, a, b, col in (("clock", "Thời gian: ", "%d:%02d" % (mm, ss), c),
                              ("alien", "Hạ gục: ", "%d/%d địch" % (R["kills"], R["total"]), c),
                              ("paw", "Pet sống sót: ", "%d/%d" % (R["alive"], len(rows)), c),
                              ("stars", "Mỗi pet nhận: ", "+%d EXP" % R["gain"], gold)):
            wa, wb = f.width(a), f.width(b)
            im = ui.icon(ic, 16)
            tot = 20 + wa + wb
            x = card.centerx - tot / 2
            if im:
                scr.blit(im, (x, y + 10 - im.get_height() / 2))
            ui.text(scr, a, f, c, (x + 20, y + 10), "midleft")
            ui.text(scr, b, ui.font(15), col if col == gold else (255, 255, 255), (x + 20 + wa, y + 10), "midleft")
            y += 24
        y += 10
        x0, x1 = card.x + 28, card.right - 28
        cols = [x0, x0 + 120, x0 + 215, x1]
        fh = ui.font(14)
        ui.text(scr, "Pet", fh, c, (cols[0], y), "topleft")
        ui.text(scr, "Sát thương", fh, c, (cols[1] + 80, y), "topright")
        ui.text(scr, "Máu", fh, c, (cols[2] + 50, y), "topright")
        ui.text(scr, "Cấp", fh, c, (cols[3], y), "topright")
        y += 26
        fr = ui.font(14, False)
        for rw in rows:
            pygame.draw.line(scr, (52, 64, 48), (x0, y - 2), (x1, y - 2))
            ui.text(scr, rw["name"], fr, c, (cols[0], y), "topleft")
            ui.text(scr, str(rw["dmg"]), fr, c, (cols[1] + 80, y), "topright")
            ui.text(scr, "✖" if rw["dead"] else "%d/%d" % (rw["hp"], rw["max"]), fr, c, (cols[2] + 50, y), "topright")
            small = ui.font(11, False)
            tail = ("%d/%d" % (rw["exp"], rw["need"])) if rw["need"] else "MAX"
            tw = small.width(tail)
            ui.text(scr, tail, small, c, (cols[3], y + 3), "topright")
            lab = ("Lv %d→%d" % (rw["from"], rw["to"])) if rw["to"] > rw["from"] else "Lv %d" % rw["to"]
            ui.text(scr, ("⬆ " if False else "") + lab, ui.font(14), gold if rw["to"] > rw["from"] else c, (cols[3] - tw - 6, y), "topright")
            y += 28
        y += 12
        r = pygame.Rect(0, 0, 150, 40); r.midtop = (card.centerx, y)
        ui.pill(scr, r, ui.hexc("#6fd13e")[:3], ui.hexc("#3d9a1e")[:3], "Về phòng chờ", ui.font(15))
        self.buttons.append((r, self.back_free))
