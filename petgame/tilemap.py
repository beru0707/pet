"""Map dạng ô (Sprite Fusion): dựng lớp, va chạm, tìm đường, vẽ.

Port từ js/map/tilemap-core.js + js/map/tilemap.js của bản JS cũ (còn trong lịch sử git). Cách bật cho 1 map: thêm "tilemap" và "tileset" vào dòng
của map trong config.MAPS. Khác bản JS: các lớp phủ (cây, nhà) không dựng thành canvas khổng lồ mà vẽ
từng ô khi cần (đỡ RAM, hợp với web); nền "under" dựng sẵn một lần ở đúng tỉ lệ màn hình.
"""
import heapq
import json
import math
import random

import pygame

from . import assets
from .config import ROOT

# Quy tắc va chạm: KHÔNG dùng cờ "collider" của Sprite Fusion (layer Rocks có cả phần ruột nằm dưới cỏ).
TM_CFG = {
    "front": ["Trees front", "Buildings"],
    "order": ["Sand", "Cliff", "Rocks", "Grass", "Stairs"],   # dưới -> trên; lớp cao nhất có mặt trong ô quyết định ô đó là gì
    "walkTop": ["Sand", "Grass", "Stairs"],                  # lớp trên cùng thuộc nhóm này thì đi được
    "raise": ["Rocks", "Cliff"],                             # Grass chồng lên các lớp này = MẶT CAO (chỉ qua cầu thang)
    "trees": ["Trees front", "Trees back"],                  # layer ĐẦU = cây phía trước
    "treeIds": [(30, 57), (106, 120)],                       # dải id ô cây; mỗi cây là khối 3x3, ô góc trái trên id 30
    "headMargin": 30,                                        # chân pet phải cách vật cản phía trên ít nhất chừng này
    "wallFade": 0.35,                                        # pet mờ tối đa chừng này khi thân chồng lên vùng cấm
    "flat": ["Miscs", "Small rocks", "Shadows"],             # vật nhỏ: luôn vẽ ở nền
    "footprint": ["Buildings"],                              # chỉ chặn hàng ô DƯỚI CÙNG của mỗi cột
    "bridge": ["Bridge - horizontal", "Bridge - vertical"],
    "connector": ["Stairs"],
    "stairWall": True,
    "stairWallPad": 0,
    "stairWallY": (0.25, 1.0),
    "walkOver": ["Stairs"],
    "footKeep": [                                            # (tên, rộng ô, cao ô, tỉ lệ chặn từ trên xuống)
        ("Lâu đài", 5, 4, 0.8), ("Nhà", 2, 3, 0.65), ("Tháp", 2, 4, 0.55), ("Mỏ vàng", 3, 2, 0.65),
    ],
    "wander": {
        "chance": 0.6,
        "w": {"door": 3, "tree": 2, "far": 2, "friend": 1.5},
        "dwell": {"door": (3, 7), "tree": (3, 7), "far": (1, 3.5), "friend": (2.5, 6)},
        "speed": (0.7, 1.25),
        "minDist": 140,
    },
    "rootBlock": 0.6,                                        # ô gốc cây chỉ chặn chừng này phần DƯỚI của ô
}


class Tilemap:
    """Một map dạng ô đã dựng: lưới va chạm + nền + danh sách cây / công trình để xếp lớp theo trục y."""

    def __init__(self, mdef, S):
        j = json.loads((ROOT / mdef["tilemap"]).read_text("utf-8"))
        tset = assets.load_image(mdef["tileset"])
        if tset is None:
            raise RuntimeError("không đọc được tileset " + mdef["tileset"])
        self.id = mdef["id"]
        self.S = S
        ts, W, H = j["tileSize"], j["mapWidth"], j["mapHeight"]
        self.ts, self.mw, self.mh = ts, W, H
        self.w, self.h = W * ts, H * ts
        self._tset, self._cols = tset, tset.get_width() // ts
        self._tsS = math.ceil(ts * S)
        self._tiles = {}
        self._ov_cache = {}
        self._build(j)

    # ---------- ô ảnh đã co theo tỉ lệ màn hình ----------
    def tile(self, tid):
        s = self._tiles.get(tid)
        if s is None:
            ts, c = self.ts, self._cols
            r = pygame.Rect((tid % c) * ts, (tid // c) * ts, ts, ts)
            if self._tset.get_rect().contains(r):
                s = pygame.transform.smoothscale(self._tset.subsurface(r), (self._tsS, self._tsS))
            else:   # id nằm ngoài ảnh tileset: không vẽ gì (giống drawImage của canvas)
                s = pygame.Surface((self._tsS, self._tsS), pygame.SRCALPHA)
            self._tiles[tid] = s
        return s

    def _blit_tile(self, surf, x, y, tid, ox, oy):
        k = self.ts * self.S
        surf.blit(self.tile(tid), (ox + round(x * k), oy + round(y * k)))

    # ---------- dựng map ----------
    def _build(self, j):
        cfg = TM_CFG
        ts, W, H = self.ts, self.mw, self.mh
        N = W * H
        layers = j["layers"]
        front_l = set(cfg["front"])
        pass_l = set(cfg["walkOver"])
        top = [-1] * N
        pr = [0] * N
        so = [0] * N
        ps = [0] * N
        fp = [0] * N
        bid = [-1] * N
        hi = [0] * N
        cn = [0] * N
        br = [0] * N
        order = {n: i for i, n in enumerate(cfg["order"])}
        walk_top = {order[n] for n in cfg["walkTop"] if n in order}
        raise_mask = 0
        for n in cfg["raise"]:
            if n in order:
                raise_mask |= 1 << order[n]
        grass_idx = order.get("Grass")
        bridge_l, conn, flat, foot = set(cfg["bridge"]), set(cfg["connector"]), set(cfg["flat"]), set(cfg["footprint"])
        tree_layers, t_front = set(cfg["trees"]), cfg["trees"][0]
        t_corner = cfg["treeIds"][0][0]

        def is_tree_id(v):
            return any(a <= v <= b for a, b in cfg["treeIds"])

        def inb(t):
            return 0 <= t["x"] < W and 0 <= t["y"] < H

        bld_cell = [0] * N
        inst, tgm, trees, tbu = {}, {}, [], []
        for L in layers:
            if L["name"] in foot:
                for t in L["tiles"]:
                    if inb(t):
                        bld_cell[t["y"] * W + t["x"]] = 1
        for L in layers:
            if L["name"] not in tree_layers:
                continue
            gm = {t["y"] * W + t["x"]: int(t["id"]) for t in L["tiles"] if inb(t)}
            ins = [-1] * N
            for k, i in gm.items():
                x, y = k % W, k // W
                rt = gm.get(k + 1)
                if i != t_corner or x >= W - 1 or rt is None or rt == t_corner or not is_tree_id(rt):
                    continue
                n = len(trees)
                trees.append({"ox": x, "oy": y, "layer": L["name"], "front": [], "tb": [], "tbu": {}})
                for dy in range(3):
                    for dx in range(3):
                        X, Y = x + dx, y + dy
                        if X < W and Y < H and (Y * W + X) in gm and ins[Y * W + X] < 0:
                            ins[Y * W + X] = n
            inst[L["name"]], tgm[L["name"]] = ins, gm
        tr0 = list(trees)
        self.trees = sorted(trees, key=lambda t: t["layer"] == t_front)   # cây phía sau vẽ trước

        under, self.bt, self.br_tiles = [], {}, {}
        for L in reversed(layers):   # JSON: layer đầu danh sách nằm TRÊN CÙNG -> vẽ từ cuối lên đầu
            name = L["name"]
            is_tree, is_bld, is_front_tree = name in tree_layers, name in foot, name == t_front
            for t in L["tiles"]:
                tid, x, y = int(t["id"]), t["x"], t["y"]
                if not (0 <= x < W and 0 <= y < H) or tid < 0:
                    continue
                k = y * W + x
                ti = inst[name][k] if is_tree and name in inst else -1
                if name in flat:
                    under.append((x, y, tid))
                elif is_tree:
                    if ti >= 0:
                        tr = tr0[ti]
                        if is_front_tree:
                            tr["front"].append((x, y, tid))
                        elif bld_cell[k]:
                            tbu.append((k, ti))
                            tr["tbu"][k] = (x, y, tid)
                        else:
                            tr["tb"].append((x, y, tid))
                    elif not is_front_tree:
                        under.append((x, y, tid))
                elif is_bld:
                    self.bt.setdefault(k, []).append(tid)
                else:
                    under.append((x, y, tid))
                oi = order.get(name)
                if oi is not None:
                    if oi > top[k]:
                        top[k] = oi
                    pr[k] |= 1 << oi
                if name in bridge_l:
                    br[k] = 1
                    self.br_tiles.setdefault(k, []).append(tid)
                if name in conn:
                    cn[k] = 1
                if name in foot:
                    fp[k] = 1
                    bid[k] = tid
                if name in pass_l:
                    ps[k] = 1

        # mặt CAO: lớp Grass trên cùng và chồng lên Rocks / Cliff
        if grass_idx is not None:
            for k in range(N):
                if top[k] == grass_idx and (pr[k] & raise_mask):
                    hi[k] = 1
            grow = []
            for k in range(N):
                if hi[k] or top[k] != grass_idx or br[k]:
                    continue
                x, y = k % W, k // W
                if (x > 0 and hi[k - 1]) or (x < W - 1 and hi[k + 1]) or (y > 0 and hi[k - W]) or (y < H - 1 and hi[k + W]):
                    grow.append(k)
            for k in grow:
                hi[k] = 1

        # hai ô công trình chồng dọc thuộc CÙNG 1 công trình khi id ô dưới - id ô trên đúng bằng bề ngang hàng ô đó
        def seg_w(k):
            l = r = 0
            while (k - l) % W > 0 and bid[k - l - 1] >= 0 and bid[k - l - 1] == bid[k - l] - 1:
                l += 1
            while (k + r + 1) % W != 0 and k + r + 1 < N and bid[k + r + 1] >= 0 and bid[k + r + 1] == bid[k + r] + 1:
                r += 1
            return l + r + 1

        def same(a, b):
            d = bid[b] - bid[a]
            wa = seg_w(a)
            w = wa if wa > 1 else seg_w(b)
            return d == w if w > 1 else 2 <= d <= 8

        for k in range(N):
            if fp[k] and (k + W >= N or not fp[k + W] or not same(k, k + W)):
                so[k] = 1   # chân công trình

        # gốc cây: tìm đường coi là vật cản, nhưng đi tay chỉ chặn phần DƯỚI (rootBlock)
        rp = [0] * N
        for tr in self.trees:
            X, Y = tr["ox"] + 1, tr["oy"] + 2
            if X < W and Y < H:
                q = Y * W + X
                if not so[q] and (ps[q] or top[q] in walk_top):
                    rp[q] = 1
                so[q] = 1
        self.rp = rp

        # đường chặn thẳng đứng ở mép hai bên cầu thang
        self.cn, self.walls, self.bands = cn, [], []
        if cfg["stairWall"]:
            pd, wy = cfg["stairWallPad"] or 0, cfg["stairWallY"]
            for k in range(N):
                if not cn[k]:
                    continue
                x, y = k % W, k // W
                if x > 0 and not cn[k - 1]:
                    self.walls.append({"x": x * ts, "y0": y * ts + wy[0] * ts, "y1": y * ts + wy[1] * ts})
                    if pd:
                        self.bands.append((x * ts - pd, y * ts, x * ts, (y + 1) * ts, x * ts - pd))
                if x < W - 1 and not cn[k + 1]:
                    self.walls.append({"x": (x + 1) * ts, "y0": y * ts + wy[0] * ts, "y1": y * ts + wy[1] * ts})
                    if pd:
                        self.bands.append(((x + 1) * ts, y * ts, (x + 1) * ts + pd, (y + 1) * ts, (x + 1) * ts + pd))

        self.walk = [1 if (ps[k] or (top[k] in walk_top and not so[k])) else 0 for k in range(N)]
        self.br, self.hi = br, hi
        self.bc = [0] * N   # ô giao với dải chặn cầu thang
        for b in self.bands:
            for y in range(int(b[1] // ts), int((b[3] - 1) // ts) + 1):
                for x in range(int(b[0] // ts), int((b[2] - 1) // ts) + 1):
                    if 0 <= x < W and 0 <= y < H:
                        self.bc[y * W + x] = 1

        # khối công trình theo cột
        self.runs = []
        for x in range(W):
            y = 0
            while y < H:
                if not fp[y * W + x]:
                    y += 1
                    continue
                y0 = y
                y += 1
                while y < H and fp[y * W + x] and same((y - 1) * W + x, y * W + x):
                    y += 1
                self.runs.append({"x": x, "y0": y0, "y1": y - 1, "mark": y * ts - 16, "tbs": []})

        # cây phía sau nằm dưới công trình: công trình thấp hơn cây -> giữ nguyên (cây liền khối);
        # công trình CAO hơn cây (đứng sau cây) -> phần cây dưới công trình vẽ cùng công trình
        moved = set()
        for k, ti in tbu:
            tr = tr0[ti]
            x, y = k % W, k // W
            tm = (tr["oy"] + 2.5) * ts
            run = next((q for q in self.runs if q["x"] == x and q["y0"] <= y <= q["y1"]), None)
            if run is None:
                continue
            if run["mark"] > tm:
                run["mark"] = max(run["mark"], tm + 1)
                continue
            if k in moved:
                continue
            moved.add(k)
            tile = tr["tbu"].pop(k, None)
            if tile:
                run["tbs"].append(tile)

        # gộp các cột liền kề của CÙNG 1 nhà thành 1 nhóm, dùng chung mark = đáy thấp nhất
        par = list(range(len(self.runs)))

        def find(i):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            return i

        def same_house(A, B):
            for y in range(max(A["y0"], B["y0"]), min(A["y1"], B["y1"]) + 1):
                a, b = bid[y * W + A["x"]], bid[y * W + B["x"]]
                if a >= 0 and b == a + 1:
                    return True
            return False

        for a, A in enumerate(self.runs):
            for b, B in enumerate(self.runs):
                if B["x"] == A["x"] + 1 and same_house(A, B):
                    par[find(a)] = find(b)
        mx = {}
        for i, r in enumerate(self.runs):
            g = find(i)
            mx[g] = max(mx.get(g, -1e18), r["mark"])
        for i, r in enumerate(self.runs):
            r["mark"] = mx[find(i)]

        # chân công trình chỉ chặn `keep` chiều cao ô, tính từ mép TRÊN xuống
        self.fp, self.fa, self.feet = [0] * N, [0.0] * N, []
        groups = {}
        for i, r in enumerate(self.runs):
            groups.setdefault(find(i), []).append(r)
        roots = {(tr["oy"] + 2) * W + tr["ox"] + 1 for tr in self.trees}
        for rs in groups.values():
            xa, xb = min(r["x"] for r in rs), max(r["x"] for r in rs)
            w, h = xb - xa + 1, max(r["y1"] - r["y0"] + 1 for r in rs)
            rule = next((q for q in cfg["footKeep"] if q[1] == w and q[2] == h), None)
            if not rule:
                continue
            self.feet.append({"name": rule[0], "x": xa, "w": w, "h": h, "y": max(r["y1"] for r in rs), "keep": rule[3]})
            for r in rs:
                k = r["y1"] * W + r["x"]
                if k in roots or not (ps[k] or top[k] in walk_top) or rule[3] >= 1:
                    continue
                self.fp[k] = 1
                self.fa[k] = ts * rule[3]

        # nền dựng sẵn ở tỉ lệ màn hình
        self.under = pygame.Surface((math.ceil(self.w * self.S), math.ceil(self.h * self.S)))
        self.under.fill((16, 32, 10))
        for x, y, tid in under:
            self._blit_tile(self.under, x, y, tid, 0, 0)

        cells = [k for k in range(N) if self.walk[k] == 1 and not br[k] and not cn[k]]
        self.cells = cells
        self._spots = None

    # ---------- vẽ ----------
    def view_items(self, camx, camy, vw, vh):
        """Danh sách (y xếp lớp, loại, đối tượng) cây / công trình đang trong khung nhìn (toạ độ thế giới)."""
        ts, out = self.ts, []
        for r in self.runs:
            if r["x"] * ts + ts < camx or r["x"] * ts > camx + vw or (r["y1"] + 1) * ts < camy or r["y0"] * ts > camy + vh:
                continue
            out.append((r["mark"], "run", r))
        for tr in self.trees:
            if (tr["ox"] + 3) * ts < camx or tr["ox"] * ts > camx + vw or (tr["oy"] + 3) * ts < camy or tr["oy"] * ts > camy + vh:
                continue
            out.append(((tr["oy"] + 2.5) * ts, "tree", tr))
        return out

    def draw_item(self, surf, kind, obj, ox, oy):
        if kind == "tree":
            front = obj["layer"] == TM_CFG["trees"][0]
            if not front:
                for x, y, tid in obj["tbu"].values():
                    self._blit_tile(surf, x, y, tid, ox, oy)
            for x, y, tid in (obj["front"] if front else obj["tb"]):
                self._blit_tile(surf, x, y, tid, ox, oy)
        else:
            for x, y, tid in obj["tbs"]:
                self._blit_tile(surf, x, y, tid, ox, oy)
            for y in range(obj["y0"], obj["y1"] + 1):
                for tid in self.bt.get(y * self.mw + obj["x"], ()):
                    self._blit_tile(surf, obj["x"], y, tid, ox, oy)

    def draw_bridge_near(self, surf, px, py, ox, oy):
        """Vẽ lại các ô cầu quanh pet đang đi DƯỚI cầu để cầu đè lên pet."""
        ts = self.ts
        for gy in range(max(0, int((py - 150) // ts)), min(self.mh, int((py + 40) // ts) + 1)):
            for gx in range(max(0, int((px - 90) // ts)), min(self.mw, int((px + 90) // ts) + 1)):
                for tid in self.br_tiles.get(gy * self.mw + gx, ()):
                    self._blit_tile(surf, gx, gy, tid, ox, oy)

    def scaled_under(self, size):
        """Nền thu nhỏ vừa khung `size` (cho chế độ xem toàn cảnh)."""
        s = self._ov_cache.get(size)
        if s is None:
            s = self._ov_cache[size] = pygame.transform.smoothscale(self.under, size)
        return s


# ======================================================================
# Va chạm
# ======================================================================
def cell_ok(T, k, deck):
    """deck = pet đang đi TRÊN cầu: chỉ ô cầu, hoặc ô mặt cao (đầu cầu)."""
    return (T.br[k] == 1 or (T.hi[k] == 1 and T.walk[k] == 1)) if deck else T.walk[k] == 1


def ground(T, k):
    return T.walk[k] == 1 or T.br[k] == 1 or T.rp[k] == 1 or T.fp[k] == 1


def head_clear(T, x, y, gy):
    m = TM_CFG["headMargin"]
    if not m:
        return True
    hy = math.floor((y - m) / T.ts)
    if hy >= gy or hy < 0:
        return True
    hx = math.floor(x / T.ts)
    if hx < 0 or hx >= T.mw:
        return False
    return ground(T, hy * T.mw + hx)


def wall_overlap(T, p):
    """Mức thân pet chồng lên vùng cấm (0..1), dùng để làm mờ nhẹ pet."""
    if not TM_CFG["wallFade"] or p.deck:
        return 0.0
    gx, n = math.floor(p.x / T.ts), 0
    for d in (18, 36, 54):
        gy = math.floor((p.y - d) / T.ts)
        if 0 <= gx < T.mw and 0 <= gy < T.mh and not ground(T, gy * T.mw + gx):
            n += 1
    return n / 3


def walkable(T, x, y, deck=False):
    gx, gy = math.floor(x / T.ts), math.floor(y / T.ts)
    if gx < 0 or gy < 0 or gx >= T.mw or gy >= T.mh:
        return False
    k = gy * T.mw + gx
    if cell_ok(T, k, deck):
        return deck or head_clear(T, x, y, gy)
    if not deck and T.fp[k] == 1:
        return (y - gy * T.ts) >= T.fa[k] and head_clear(T, x, y, gy)
    return (not deck) and T.rp[k] == 1 and (y - gy * T.ts) < T.ts * (1 - TM_CFG["rootBlock"])


def deck_at(T, k, deck):
    return True if (T.br[k] and T.hi[k]) else (bool(deck) if T.br[k] else False)


def stand_ok(T, x, y, deck=False):
    """Pet đứng được tại (x, y): ít nhất 2 / 3 điểm (giữa, trái 15px, phải 15px) đi được."""
    return (walkable(T, x, y, deck) + walkable(T, x - 15, y, deck) + walkable(T, x + 15, y, deck)) >= 2


def snap(T, p):
    """Pet đang đứng chỗ không đi được -> đưa tới ô đi được gần nhất."""
    gx, gy = math.floor(p.x / T.ts), math.floor(p.y / T.ts)
    p.deck = False
    for r in range(1, 60):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                X, Y = gx + dx, gy + dy
                if X < 0 or Y < 0 or X >= T.mw or Y >= T.mh or not T.walk[Y * T.mw + X]:
                    continue
                if not stand_ok(T, (X + .5) * T.ts, (Y + .5) * T.ts, False):
                    continue
                p.x, p.y = (X + .5) * T.ts, (Y + .5) * T.ts
                p.tx = p.ty = None
                p.path = p.dest = None
                p.deck = deck_at(T, Y * T.mw + X, False)
                return


def level_blocked(T, ka, kb):
    """Bước từ ô ka sang kb có đổi tầng (cao <-> thấp) mà không qua cầu thang không."""
    return ka != kb and T.hi[ka] != T.hi[kb] and not T.cn[ka] and not T.cn[kb]


def cell_at(T, x, y):
    gx, gy = math.floor(x / T.ts), math.floor(y / T.ts)
    return -1 if (gx < 0 or gy < 0 or gx >= T.mw or gy >= T.mh) else gy * T.mw + gx


def crosses(T, ax, ay, bx, by):
    """Đoạn a -> b có băng ngang đường chặn cầu thang không."""
    if not T.walls or ax == bx:
        return False
    for w in T.walls:
        if (ax < w["x"]) == (bx < w["x"]):
            continue
        y = ay + (by - ay) * (w["x"] - ax) / (bx - ax)
        if w["y0"] - 20 < y < w["y1"] + 20:
            return True
    return False


def bad_move(T, ax, ay, bx, by, deck):
    if crosses(T, ax, ay, bx, by):
        return True
    if deck:
        return False
    ka, kb = cell_at(T, ax, ay), cell_at(T, bx, by)
    return ka >= 0 and kb >= 0 and level_blocked(T, ka, kb)


def pet_sort_y(T, p):
    """Khoá xếp lớp theo y: pet ở dải dưới ĐƯỢC ĐI của ô chân công trình thì vẽ đè lên công trình."""
    if p.deck:
        return p.y
    gy = math.floor(p.y / T.ts)
    if gy < 0 or gy >= T.mh:
        return p.y
    y = p.y
    for dx in (-15, 0, 15):
        gx = math.floor((p.x + dx) / T.ts)
        if gx < 0 or gx >= T.mw:
            continue
        k = gy * T.mw + gx
        if T.fp[k] != 1 or p.y - gy * T.ts < T.fa[k]:
            continue
        r = next((q for q in T.runs if q["x"] == gx and q["y0"] <= gy <= q["y1"]), None)
        if r:
            y = max(y, r["mark"] + 1)
    return y


def try_move(T, p, nx, ny, dt):
    """Đặt pet tới (nx, ny) theo luật va chạm: trượt theo từng trục, không được thì đứng lại. Trả về True nếu bị chặn."""
    ox, oy, dk = p.x, p.y, p.deck
    blocked = False
    if bad_move(T, ox, oy, nx, ny, dk) or (stand_ok(T, ox, oy, dk) and not stand_ok(T, nx, ny, dk)):
        blocked = True
        if not bad_move(T, ox, oy, ox, ny, dk) and stand_ok(T, ox, ny, dk):
            nx = ox
        elif not bad_move(T, ox, oy, nx, oy, dk) and stand_ok(T, nx, oy, dk):
            ny = oy
        else:
            nx, ny = ox, oy
    p.x, p.y = nx, ny
    gx, gy = math.floor(p.x / T.ts), math.floor(p.y / T.ts)
    if 0 <= gx < T.mw and 0 <= gy < T.mh:
        p.deck = deck_at(T, gy * T.mw + gx, p.deck)
    # dải sát cầu thang không chặn cứng: đẩy nhẹ pet ra ngoài để trượt dọc theo mép
    if not p.deck and T.bands:
        for b in T.bands:
            if b[0] <= p.x < b[2] and b[1] <= p.y < b[3]:
                d = b[4] - p.x
                nx2 = p.x + math.copysign(min(abs(d), max(dt * 180, .5)), d)
                if stand_ok(T, nx2, p.y, False):
                    p.x = nx2
                break
    return blocked


# ======================================================================
# Tìm đường
# ======================================================================
def _root_ok(T, k):
    return T.rp[k] == 1 and TM_CFG["rootBlock"] < 1


def _foot_ok(T, k):
    return T.fp[k] == 1 and T.fa[k] < T.ts


def _partial(T, k):
    return _root_ok(T, k) or _foot_ok(T, k)


def cell_pt(T, k):
    x, y = k % T.mw, k // T.mw
    if _root_ok(T, k):
        f = (1 - TM_CFG["rootBlock"]) / 2
    elif _foot_ok(T, k):
        f = (T.fa[k] / T.ts + 1) / 2
    else:
        f = .5
    return {"x": (x + .5) * T.ts, "y": (y + f) * T.ts}


def los(T, a, b, deck):
    """Đoạn thẳng a -> b có đi được không (mẫu mỗi px, cùng quy tắc 2/3 điểm với try_move)."""
    d = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
    n = max(1, math.ceil(d if d < 120 else d / 3))   # đoạn ngắn: mỗi 1px (bắt vệt hẹp sượt góc vách); đoạn dài: mỗi 3px cho nhanh
    if crosses(T, a["x"], a["y"], b["x"], b["y"]):
        return False
    pk = -1
    for i in range(n + 1):
        x = a["x"] + (b["x"] - a["x"]) * i / n
        y = a["y"] + (b["y"] - a["y"]) * i / n
        ck = cell_at(T, x, y)
        if not deck and pk >= 0 and ck >= 0 and level_blocked(T, pk, ck):
            return False
        pk = ck
        if (walkable(T, x, y, deck) + walkable(T, x - 15, y, deck) + walkable(T, x + 15, y, deck)) < 2:
            return False
    return True


def find_path(T, sx, sy, tx, ty, deck0=False):
    """Mảng điểm {x, y, d} cần đi qua (có thể rỗng nếu đã sát đích), hoặc None nếu không có đường."""
    W, H, ts = T.mw, T.mh, T.ts
    N = W * H
    sgx, sgy = math.floor(sx / ts), math.floor(sy / ts)
    if sgx < 0 or sgy < 0 or sgx >= W or sgy >= H:
        return None
    INF = float("inf")
    s0 = (sgy * W + sgx) * 2 + (1 if deck0 else 0)
    dist, prev = [INF] * (2 * N), [-1] * (2 * N)
    dist[s0] = 0

    # ô đích: chính ô được bấm nếu tới được, không thì ô tới được gần điểm bấm nhất
    tgx, tgy = math.floor(tx / ts), math.floor(ty / ts)
    skip = -1
    inside = 0 <= tgx < W and 0 <= tgy < H
    if inside and _root_ok(T, tgy * W + tgx):   # bấm vào phần DƯỚI (bị chặn) của gốc cây: bỏ ô đó
        f, free = (ty - tgy * ts) / ts, 1 - TM_CFG["rootBlock"]
        if f >= free and f - free > 1 - f:
            skip = tgy * W + tgx
    if inside and _foot_ok(T, tgy * W + tgx):   # bấm vào phần TRÊN (bị chặn) của chân công trình
        f, keep = (ty - tgy * ts) / ts, T.fa[tgy * W + tgx] / ts
        if f < keep and f < keep - f:
            skip = tgy * W + tgx
    want = tgy * W + tgx if (inside and skip < 0) else -1   # có ô đích rõ ràng: dừng sớm + A*

    def hcost(x, y):
        if want < 0:
            return 0.0
        a, b = abs(x - tgx), abs(y - tgy)
        return (a + b) + (1.414 - 2) * min(a, b)   # octile: không vượt chi phí thật

    heap = [(hcost(sgx, sgy), 0.0, s0)]

    def step0(d, X, Y):
        if X < 0 or Y < 0 or X >= W or Y >= H or not cell_ok(T, Y * W + X, d):
            return -1
        return 1 if deck_at(T, Y * W + X, d) else 0

    def step(d, X, Y):
        if d == 0 and 0 <= X < W and 0 <= Y < H and _partial(T, Y * W + X) and not cell_ok(T, Y * W + X, d):
            return 0
        return step0(d, X, Y)

    while heap:
        _, c, st = heapq.heappop(heap)
        if c > dist[st]:
            continue
        k, d = st >> 1, st & 1
        if k == want:
            break   # tới ô đích: đường ngắn nhất đã có
        x, y = k % W, k // W
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if not dx and not dy:
                    continue
                X, Y = x + dx, y + dy
                nd2 = step(d, X, Y)
                if nd2 < 0:
                    continue
                kk = Y * W + X
                if dx and dy and (step0(d, x + dx, y) < 0 or step0(d, x, y + dy) < 0):
                    continue   # không cắt góc vật cản
                if not d and ((_root_ok(T, k) and Y > y) or (_root_ok(T, kk) and y > Y)):
                    continue   # ô gốc cây: không ra / vào từ phía dưới
                if not d and ((_foot_ok(T, k) and Y < y) or (_foot_ok(T, kk) and y < Y)):
                    continue   # ô chân công trình: không ra / vào từ phía trên
                if not d and (_partial(T, k) or _partial(T, kk)) and not los(T, cell_pt(T, k), cell_pt(T, kk), False):
                    continue
                if dx and dy and (T.cn[y * W + x + dx] or T.cn[(y + dy) * W + x] or T.cn[kk] != T.cn[k]):
                    continue   # gần cầu thang: chỉ đi thẳng
                if (T.bc[k] or T.bc[kk]) and not los(T, cell_pt(T, k), cell_pt(T, kk), bool(d)):
                    continue
                if not d and level_blocked(T, k, kk):
                    continue
                if dx and T.cn[kk] != T.cn[k]:
                    continue   # vào / ra cầu thang chỉ đi THẲNG ĐỨNG
                ns, nd = kk * 2 + nd2, c + (1.414 if dx and dy else 1)
                if nd < dist[ns]:
                    dist[ns], prev[ns] = nd, st
                    heapq.heappush(heap, (nd + hcost(X, Y), nd, ns))

    def cd(k):
        return min(dist[k * 2], dist[k * 2 + 1])

    goal, exact = -1, False
    if skip < 0 and inside and cd(tgy * W + tgx) < INF:
        goal, exact = tgy * W + tgx, True
    else:
        best = INF
        for k in range(N):
            if k == skip or cd(k) == INF:
                continue
            cp = cell_pt(T, k)
            d = math.hypot(cp["x"] - tx, cp["y"] - ty)
            if d < best - 1e-6 or (abs(d - best) <= 1e-6 and goal >= 0 and cd(k) < cd(goal)):
                best, goal = d, k
    if goal < 0:
        return None
    gs = goal * 2 if dist[goal * 2] <= dist[goal * 2 + 1] else goal * 2 + 1
    sts, st = [], gs
    while st != s0 and st >= 0:
        sts.append(st)
        st = prev[st]
    sts.reverse()
    pts = [{"x": sx, "y": sy, "d": bool(deck0)}]
    for st in sts:
        cp = cell_pt(T, st >> 1)
        pts.append({"x": cp["x"], "y": cp["y"], "d": (st & 1) == 1})
    if len(pts) > 1 and not los(T, pts[0], pts[1], pts[0]["d"]):   # xuất phát lệch tâm ô: về tâm ô trước
        c0 = {**cell_pt(T, sgy * W + sgx), "d": pts[0]["d"]}
        if math.hypot(c0["x"] - pts[0]["x"], c0["y"] - pts[0]["y"]) > 4:
            pts.insert(1, c0)
    out, i = [], 0   # rút gọn: chỉ nối tắt trong cùng 1 trạng thái trên / dưới cầu

    def same_state(a, b):
        return all(pts[q]["d"] == pts[a]["d"] for q in range(a, b + 1))

    while i < len(pts) - 1:
        j = min(len(pts) - 1, i + 40)
        while j > i + 1 and not (same_state(i, j) and los(T, pts[i], pts[j], pts[i]["d"])):
            j -= 1
        out.append(pts[j])
        i = j
    if exact:
        prev_p = out[-2] if len(out) > 1 else pts[0]
        tp = {"x": tx, "y": ty, "d": out[-1]["d"] if out else pts[0]["d"]}
        if prev_p["d"] == tp["d"] and los(T, prev_p, tp, tp["d"]):
            if out:
                out[-1] = tp
            else:
                out.append(tp)
    return out


# ======================================================================
# Đi lang thang theo map
# ======================================================================
def wander_spots(T):
    if T._spots:
        return T._spots
    ts, W = T.ts, T.mw
    S = {"door": [], "tree": [], "cells": T.cells}
    for f in T.feet:
        spots = []
        for x in range(f["x"], f["x"] + f["w"]):
            k = f["y"] * W + x
            if T.fp[k] != 1:
                continue
            spots.append({"x": (x + .5) * ts, "y": f["y"] * ts + (T.fa[k] + ts) / 2})     # dải dưới sát công trình
            spots.append({"x": (x + .5) * ts, "y": (f["y"] + 1) * ts + ts * .45})          # ngay trước công trình
        if spots:
            S["door"].append(spots)
    for tr in T.trees:
        k, x, spots = (tr["oy"] + 2) * W + tr["ox"] + 1, (tr["ox"] + 1.5) * ts, []
        if T.rp[k] == 1:
            spots.append({"x": x, "y": (tr["oy"] + 2) * ts + ts * (1 - TM_CFG["rootBlock"]) / 2})   # sau thân cây
        if tr["oy"] + 3 < T.mh:
            spots.append({"x": x, "y": (tr["oy"] + 3.4) * ts})                                      # trước cây
        if spots:
            S["tree"].append(spots)
    T._spots = S
    return S


def wander_goal(T, p, kind, friends):
    S = wander_spots(T)
    ts, min_d = T.ts, TM_CFG["wander"]["minDist"]
    for _ in range(8):
        q = None
        if kind == "door" and S["door"]:
            q = random.choice(random.choice(S["door"]))
        elif kind == "tree" and S["tree"]:
            q = random.choice(random.choice(S["tree"]))
        elif kind == "far" and S["cells"]:
            k = random.choice(S["cells"])
            q = {"x": (k % T.mw + .5) * ts, "y": (k // T.mw + .5) * ts}
        elif kind == "friend":
            fr = [o for o in friends if o is not p and not o.deck]
            if fr:
                o = random.choice(fr)
                q = {"x": o.x + random.choice((-1, 1)) * random.uniform(40, 75), "y": o.y + random.uniform(-8, 12)}
        if not q:
            return None
        q = {"x": q["x"] + random.uniform(-10, 10), "y": q["y"]}
        if math.hypot(q["x"] - p.x, q["y"] - p.y) < min_d or not stand_ok(T, q["x"], q["y"], False):
            continue
        return q
    return None


def pick_wander(T, p, friends):
    """Chọn điểm hẹn có nghĩa (cửa nhà, gốc cây, chỗ xa, cạnh bạn). Trả về (điểm, loại) hoặc None."""
    C = TM_CFG["wander"]
    if random.random() > C["chance"]:
        return None
    r = sum(C["w"].values()) * random.random()
    kind = None
    for k, w in C["w"].items():
        r -= w
        if r <= 0:
            kind = k
            break
    q = kind and wander_goal(T, p, kind, friends)
    return (q, kind) if q else None
