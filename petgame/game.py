"""Vòng lặp game: chế độ thả thú (free), chọn thú (pick), chiến đấu (fight), kết quả (result)."""
import math, random
import pygame
from . import assets, save
from .config import (CW, CH, MAPS, PET_DEF, BATTLE_CFG, LEVEL_CFG, PET_BATTLE, PET_BATTLE_DEFAULT,
                     KEY_SPEED_WALK, SELECTED_SPEED_MUL, ENEMY_TYPES, map_by_id, pet_exp_need)
from .sprites import Actor

WIN = (1280, 640)
BAR_H = 44
WORLD_VIEW = (WIN[0], WIN[1] - BAR_H)
S = min(WORLD_VIEW[0] / CW, WORLD_VIEW[1] / CH)
OX = (WORLD_VIEW[0] - CW * S) / 2
OY = BAR_H + (WORLD_VIEW[1] - CH * S) / 2
X0, X1, Y0, Y1 = 90, CW - 90, 170, 960
GRAV, JUMP_V = 2600.0, 900.0


def clampx(x): return max(X0, min(X1, x))
def clampy(y): return max(Y0, min(Y1, y))


class Pet(Actor):
    def __init__(self, name, lv=1, exp=0):
        super().__init__(name, "pet")
        self.lv, self.exp = lv, exp
        self.x, self.y = random.uniform(X0 + 100, X1 - 100), random.uniform(Y0 + 100, Y1 - 100)
        self.tx = self.ty = None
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

    def move_to(self, x, y):
        self.tx, self.ty = clampx(x), clampy(y)

    def step_move(self, dt, speed):
        if self.tx is None:
            return False
        dx, dy = self.tx - self.x, self.ty - self.y
        d = math.hypot(dx, dy)
        if d < 4:
            self.tx = None
            return False
        k = min(1.0, speed * dt / d)
        self.x += dx * k
        self.y += dy * k
        if abs(dx) > 1:
            self.face_left = dx < 0
        return True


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
        pygame.display.set_caption("Pet Map (Python)")
        self.font = pygame.font.Font(None, 24)
        self.big = pygame.font.Font(None, 52)
        self.small = pygame.font.Font(None, 20)
        sv = save.load()
        self.map_i = sv.get("map", 0) % len(MAPS)
        stats = sv.get("pets", {})
        self.pets = [Pet(d["name"], *stats.get(d["name"], [1, 0])) for d in PET_DEF]
        self.selected = None
        self.mode = "free"
        self.toast_msg, self.toast_t = "", 0.0
        self.picked = []
        self.speed = 1
        self.auto = True
        self.buttons = []
        self.floats = []
        self.projs = []
        self.enemies = []
        self.result = None
        self.clock_t = 0.0

    # ---------- tiện ích ----------
    def toast(self, m, t=2.2): self.toast_msg, self.toast_t = m, t

    def persist(self):
        save.store({"map": self.map_i, "pets": {p.name: [p.lv, p.exp] for p in self.pets}})

    def to_world(self, sx, sy): return (sx - OX) / S, (sy - OY) / S

    def pet_at(self, wx, wy, pool):
        best, bd = None, 1e9
        for p in pool:
            if abs(wx - p.x) < 60 and -p.h * 1.05 < wy - p.y < 20:
                d = abs(wx - p.x) + abs(wy - p.y)
                if d < bd: best, bd = p, d
        return best

    # ---------- sự kiện ----------
    def event(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            for r, fn in self.buttons:
                if r.collidepoint(e.pos):
                    fn()
                    return
            wx, wy = self.to_world(*e.pos)
            if self.mode == "free":
                hit = self.pet_at(wx, wy, self.pets)
                if hit:
                    self.selected = None if hit is self.selected else hit
                elif self.selected:
                    self.selected.move_to(wx, wy)
            elif self.mode == "pick":
                hit = self.pet_at(wx, wy, self.pets) or self.pick_card_at(e.pos)
                if hit: self.toggle_pick(hit)
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_SPACE and self.selected and not self.selected.jumping and self.mode == "free":
                self.selected.jumping, self.selected.vz = True, JUMP_V
            elif e.key == pygame.K_RETURN and self.selected and self.mode == "free":
                self.selected.set_state("attack", True)
            elif e.key == pygame.K_ESCAPE:
                self.selected = None

    def pick_card_at(self, pos):
        for p, r in getattr(self, "cards", []):
            if r.collidepoint(pos): return p
        return None

    def toggle_pick(self, p):
        if p in self.picked: self.picked.remove(p)
        elif len(self.picked) < BATTLE_CFG["maxPets"]: self.picked.append(p)
        else: self.toast("Toi da %d thu" % BATTLE_CFG["maxPets"])

    # ---------- trạng thái ----------
    def next_map(self):
        self.map_i = (self.map_i + 1) % len(MAPS); self.persist()

    def start_pick(self):
        self.mode, self.picked = "pick", []
        self.selected = None

    def start_fight(self):
        if not self.picked:
            self.toast("Chon it nhat 1 thu"); return
        self.mode = "fight"
        self.fighters = list(self.picked)
        for i, p in enumerate(self.fighters):
            p.hp = p.maxhp
            p.x, p.y = 380 + (i % 2) * 120, 300 + i * 110
            p.face_left = False
            p.tx = None; p.z = p.vz = 0; p.jumping = False
            p.cdt = 0.0; p.hit_done = False; p.dead = False; p.set_state("idle")
        self.map_i = next(i for i, m in enumerate(MAPS) if m["id"] == BATTLE_CFG["map"])
        self.wave, self.spawned, self.spawn_t, self.rest = 0, 0, 0.5, 0.0
        self.enemies, self.projs, self.floats = [], [], []
        self.kills = 0

    def end_fight(self, win):
        for p in self.fighters:
            gain = LEVEL_CFG["expKill"] * self.kills
            gain += LEVEL_CFG["expWin"] if win else 0
            if not win: gain = int(gain * LEVEL_CFG["expLose"])
            p.lv_up = p.add_exp(gain)
            p.gain = gain
        self.result = (win, [(p.name, p.gain, p.lv, p.lv_up) for p in self.fighters])
        self.persist(); self.mode = "result"

    def back_free(self):
        self.mode = "free"; self.result = None
        for p in self.pets:
            p.hp = p.maxhp; p.set_state("idle"); p.z = p.vz = 0; p.jumping = False

    # ---------- cập nhật ----------
    def update(self, dt):
        self.clock_t += dt
        self.toast_t = max(0, self.toast_t - dt)
        if self.mode == "fight":
            dt *= self.speed
            self.upd_fight(dt)
        else:
            self.upd_free(dt)
        for f in self.floats: f[2] -= 60 * dt; f[4] -= dt
        self.floats = [f for f in self.floats if f[4] > 0]

    def upd_free(self, dt):
        keys = pygame.key.get_pressed()
        for p in self.pets:
            p.t += dt
            if p is self.selected and self.mode == "free":
                kx = keys[pygame.K_d] - keys[pygame.K_a] + keys[pygame.K_RIGHT] - keys[pygame.K_LEFT]
                ky = keys[pygame.K_s] - keys[pygame.K_w] + keys[pygame.K_DOWN] - keys[pygame.K_UP]
                if kx or ky:
                    n = math.hypot(kx, ky); p.tx = None
                    sp = KEY_SPEED_WALK * SELECTED_SPEED_MUL * 2.2
                    p.x = clampx(p.x + kx / n * sp * dt); p.y = clampy(p.y + ky / n * sp * dt)
                    if kx: p.face_left = kx < 0
                    moving = True
                else:
                    moving = p.step_move(dt, KEY_SPEED_WALK * SELECTED_SPEED_MUL * 2.2)
            else:
                moving = p.step_move(dt, KEY_SPEED_WALK)
                if not moving and p.state not in ("attack",):
                    p.wait -= dt
                    if p.wait <= 0:
                        p.move_to(p.x + random.uniform(-300, 300), p.y + random.uniform(-160, 160))
                        p.wait = random.uniform(1.5, 5)
            if p.jumping:
                p.z += p.vz * dt; p.vz -= GRAV * dt
                if p.z <= 0: p.z = p.vz = 0; p.jumping = False
            if p.jumping:
                p.set_state("jumpup" if p.vz > 0 else "jumpfall")
            elif p.state == "attack":
                if p.finished(): p.set_state("idle")
            else:
                fast = p is self.selected and moving
                p.set_state(("run" if fast else "walk") if moving else "idle")

    def upd_fight(self, dt):
        cfg = BATTLE_CFG
        alive_pets = [p for p in self.fighters if p.hp > 0]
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
            p.cdt = max(0, getattr(p, "cdt", 0) - dt)
            if p.state == "attack":
                fr = p.frames()
                if not p.hit_done and fr and p.t * p.spec().get("fps", 12) >= len(fr) / 2:
                    p.hit_done = True
                    if tgt and math.hypot(tgt.x - p.x, tgt.y - p.y) <= p.range + 40:
                        self.hit_enemy(tgt, p.dmg, p)
                if p.finished(): p.set_state("idle")
                continue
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
    def btn(self, x, label, fn, w=130, on=False):
        r = pygame.Rect(x, 6, w, BAR_H - 12)
        pygame.draw.rect(self.screen, (255, 200, 60) if on else (70, 90, 120), r, border_radius=8)
        t = self.font.render(label, True, (20, 20, 30) if on else (255, 255, 255))
        self.screen.blit(t, t.get_rect(center=r.center))
        self.buttons.append((r, fn))
        return x + w + 8

    def draw_bar(self, a, b, r):
        w = 70 * S * 2
        x, y = OX + a * S - w / 2, OY + b * S
        pygame.draw.rect(self.screen, (40, 40, 40), (x, y, w, 7))
        pygame.draw.rect(self.screen, (90, 220, 90) if r > .35 else (230, 80, 60), (x, y, w * max(0, r), 7))

    def draw(self):
        scr = self.screen
        scr.fill((18, 22, 30))
        self.buttons = []
        bg = assets.background(MAPS[self.map_i], (round(CW * S), round(CH * S)))
        scr.blit(bg, (OX, OY))
        x = 8
        if self.mode == "free":
            x = self.btn(x, "Chien dau", self.start_pick, on=True)
            x = self.btn(x, "Map: " + MAPS[self.map_i]["id"], self.next_map, 190)
            h = self.small.render("Click chon thu | click dat di chuyen | WASD | Space nhay | Enter tan cong", True, (200, 210, 230))
            scr.blit(h, (x + 10, 14))
        elif self.mode == "fight":
            x = self.btn(x, "Toc do x%d" % self.speed, lambda: setattr(self, "speed", {1: 2, 2: 4, 4: 1}[self.speed]))
            x = self.btn(x, "Thoat", lambda: self.end_fight(False), 90)
            t = self.font.render("Dot %d/%d" % (min(self.wave + 1, len(BATTLE_CFG["waves"])), len(BATTLE_CFG["waves"])), True, (255, 255, 255))
            scr.blit(t, (x + 10, 14))
        if self.mode in ("free", "fight"):
            pool = self.pets if self.mode == "free" else self.fighters
            items = [(p.y, 0, p) for p in pool] + [(e.y, 1, e) for e in getattr(self, "enemies", [])] if self.mode == "fight" else [(p.y, 0, p) for p in pool]
            for _, _, a in sorted(items, key=lambda t: t[0]):
                if a.kind == "pet":
                    sh = pygame.Surface((int(70 * S), int(18 * S)), pygame.SRCALPHA)
                    pygame.draw.ellipse(sh, (0, 0, 0, 90), sh.get_rect())
                    scr.blit(sh, (OX + a.x * S - sh.get_width() / 2, OY + a.y * S - sh.get_height() / 2))
                    ay = a.y; a.y -= a.z
                    dead = a.state == "dead"
                    a.draw(scr, S, OX, OY, loop=not dead, tint=(90, 50, 50) if a.hurt_t > 0 else None)
                    a.y = ay
                    if a is self.selected:
                        pygame.draw.ellipse(scr, (255, 230, 90), (OX + a.x * S - 40 * S, OY + a.y * S - 10 * S, 80 * S, 20 * S), 3)
                    if self.mode == "fight" and not dead:
                        self.draw_bar(a.x, a.y - a.h - 8, a.hp / a.maxhp)
                    elif self.mode == "free":
                        l = self.small.render(f"{a.name} Lv{a.lv}", True, (255, 255, 255))
                        scr.blit(l, (OX + a.x * S - l.get_width() / 2, OY + (a.y - a.h - 18) * S))
                else:
                    a.draw(scr, S, OX, OY, loop=not a.dead, alpha=int(255 * max(0, a.fade)))
                    if not a.dead: self.draw_bar(a.x, a.y - a.h - 8, a.hp / a.maxhp)
            for pr in self.projs:
                pygame.draw.circle(scr, (210, 210, 190), (OX + pr["x"] * S, OY + pr["y"] * S), max(3, int(14 * S)))
            for f in self.floats:
                t = self.font.render(f[3], True, f[5]); scr.blit(t, (OX + f[0] * S, OY + f[2] * S))
        elif self.mode == "pick":
            self.draw_pick()
        elif self.mode == "result":
            self.draw_result()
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
            r = pygame.Rect(x0 + (i % 4) * (cw + gap), 130 + (i // 4) * (ch + gap), cw, ch)
            on = p in self.picked
            pygame.draw.rect(scr, (255, 200, 60) if on else (60, 76, 100), r, border_radius=12)
            p.x, p.y = 0, 0
            pw = pygame.Surface((cw, ch), pygame.SRCALPHA)
            p.set_state("idle"); p.t = self.clock_t
            p.x, p.y = 0, 0
            fr = p.frames()
            if fr:
                im = fr[p.frame_index()]
                k = 100 / im.get_height()
                im = assets.scaled(im, im.get_width() * k, 100, p.face_left != p.sprite_left)
                scr.blit(im, im.get_rect(center=(r.centerx, r.y + 70)))
            l = self.font.render(f"{p.name}  Lv{p.lv}", True, (20, 20, 30) if on else (255, 255, 255))
            scr.blit(l, l.get_rect(center=(r.centerx, r.bottom - 38)))
            e = self.small.render(f"EXP {p.exp}/{pet_exp_need(p.lv)}", True, (20, 20, 30) if on else (200, 210, 230))
            scr.blit(e, e.get_rect(center=(r.centerx, r.bottom - 16)))
            self.cards.append((p, r))
        self.btn(WIN[0] // 2 - 140, "Bat dau", self.start_fight, 130, on=bool(self.picked))
        self.btn(WIN[0] // 2 + 10, "Quay lai", lambda: setattr(self, "mode", "free"), 130)
        self.buttons[-2] = (self.buttons[-2][0].move(0, 0).move(0, 0), self.start_fight)
        # nút nằm thấp hơn thanh trên: chuyển xuống dưới
        for i, (r, fn) in enumerate(self.buttons[-2:]):
            r2 = r.move(0, 520 - r.y); self.buttons[-2 + i] = (r2, fn)
            pygame.draw.rect(scr, (255, 200, 60) if (i == 0 and self.picked) else (70, 90, 120), r2, border_radius=8)
            t = self.font.render(["Bat dau", "Quay lai"][i], True, (20, 20, 30) if (i == 0 and self.picked) else (255, 255, 255))
            scr.blit(t, t.get_rect(center=r2.center))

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
