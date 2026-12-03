"""Cấu hình game: kích thước thế giới, danh sách map, thú, quái, thông số trận đánh.

Dữ liệu thú và quái nằm ở petgame/data/*.json (chuyển từ bản JS cũ, còn trong lịch sử git).
Muốn đổi số đợt / máu / sát thương: sửa BATTLE_CFG, LEVEL_CFG ở đây hoặc ENEMY JSON.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"

# Kích thước thế giới (tỉ lệ khớp ảnh nền 3072x1376)
CW, CH = 2286, 1024
SAVE_KEY = "petmap_py_v1"

# Vùng đi được: đa giác (cả map đều dùng chung)
WALK_POLY = [(90, 170), (CW - 90, 170), (CW - 90, 960), (90, 960)]

MAPS = [
    {"id": "grass", "name": "Đồng cỏ", "bg": "assets/background/grass.webp",
     "tilemap": "assets/maps/grass.json", "tileset": "assets/maps/spritesheet.webp"},
    {"id": "fire", "name": "Lửa", "bg": "assets/background/fire.webp"},
    {"id": "beach", "name": "Bãi biển", "bg": "assets/background/beach.webp"},
    {"id": "jura", "name": "Jura Tempest", "bg": "assets/background/jura.webp"},
]
PETS_START_PLACED = True

# ---- Thú ----
PET_BASE_SIZE = 100          # chiều cao khung thú (px thế giới)
KEY_SPEED_WALK = 46          # tốc độ đi khi người chơi điều khiển
SELECTED_SPEED_MUL = 2       # pet đang chọn đi nhanh gấp đôi
SPRITE_MAX = 144             # cạnh dài tối đa của 1 khung sau khi cắt (tiết kiệm RAM)

# ---- Trận đánh ----
BATTLE_CFG = {
    "map": "fire",
    "maxPets": 5,
    "waveRest": 3,
    "hpGrow": 0.25,
    "blastRadius": 120,
    "barDY": 105,
    "waves": [
        {"type": "zombie", "count": 4, "gap": 2.4},
        {"type": "skeleton", "count": 3, "gap": 2.4},
        {"type": "zombie", "count": 5, "gap": 1.6},
        {"type": "skeleton", "count": 5, "gap": 1.8},
    ],
}
LEVEL_CFG = {"max": 20, "expBase": 40, "expStep": 20, "expKill": 6, "expWin": 30,
             "expLose": 0.5, "hpPerLv": 0.12, "dmgPerLv": 0.10}
PET_BATTLE_DEFAULT = {"hp": 100, "dmg": 12, "range": 170, "cd": 1.6}
PET_BATTLE = {}   # ví dụ: {"Chicken": {"hp": 90, "dmg": 14, "range": 200, "cd": 1.4}}


def pet_exp_need(lv):
    return LEVEL_CFG["expBase"] + LEVEL_CFG["expStep"] * (lv - 1)


# ---- Nạp dữ liệu JSON ----
def _load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


_PET_DATA = _load("pets.json")
_ENEMY_DATA = _load("enemies.json")

PET_DEF = _PET_DATA["defs"]
# PET_ANIM[tên] = {trạng thái: spec}; spec = {src, cols, rows, max, fps?, dx?, dy?, scale?, stride?}
PET_ANIM = {name: c["extra"] for name, c in _PET_DATA["anim"].items()}

EN_LOOP = {"idle", "walk", "run"}


def _build_enemy_types():
    out = {}
    for d in _ENEMY_DATA["defs"]:
        ex = _ENEMY_DATA["anim"][d["key"]]["extra"]
        t = {k: v for k, v in d.items() if k not in ("key", "dir", "scale", "ox", "oy", "sw", "sh")}
        t["h"] = 100 * d["scale"]
        t["ax"] = 0.5 - d["ox"] / (d["sw"] / d["sh"])
        t["anchor"] = 1 - d["oy"]
        t["sheets"], t["anim"] = {}, {}
        for k, a in ex.items():
            n = a.get("frames") or a["cols"] * a["rows"]
            t["sheets"][k] = {**a, "frames": n}
            if k != "stone":
                t["anim"][k] = {"sheet": k, "n": n, "fps": a.get("fps", 12), "loop": k in EN_LOOP,
                                "hitAt": a.get("hitAt", 0), "scale": a.get("scale", 1),
                                "dx": a.get("dx", 0), "dy": a.get("dy", 0)}
        out[d["key"]] = t
    return out


ENEMY_TYPES = _build_enemy_types()


def map_by_id(mid):
    return next((m for m in MAPS if m["id"] == mid), None)
