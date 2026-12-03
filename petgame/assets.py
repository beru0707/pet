"""Nạp ảnh và cắt sprite sheet. Mọi ảnh được cache; ảnh thế giới được co sẵn theo tỉ lệ màn hình."""
import pygame
from .config import ROOT, SPRITE_MAX

_img_cache = {}
_sheet_cache = {}
_scaled_cache = {}


def load_image(rel, alpha=True):
    """Nạp 1 ảnh theo đường dẫn tương đối từ gốc repo. Trả về None nếu lỗi."""
    if rel in _img_cache:
        return _img_cache[rel]
    surf = None
    # bản web (pygbag) có thể không đọc được WebP: workflow đổi sang .png / .jpg, ở đây tự thử lần lượt
    tries = [rel] + ([rel[:-5] + ext for ext in (".png", ".jpg")] if rel.endswith(".webp") else [])
    for r in tries:
        try:
            surf = pygame.image.load(str(ROOT / r))
            surf = surf.convert_alpha() if alpha else surf.convert()
            break
        except (pygame.error, FileNotFoundError):
            continue
    if surf is None:
        print("[ASSETS] không đọc được", rel)
    _img_cache[rel] = surf
    return surf


def load_sheet(spec):
    """Cắt sprite sheet thành các khung theo lưới cols x rows.

    spec: {src, cols, rows, max?, frames?}. Bỏ các ô trống ở cuối sheet.
    Trả về list[Surface] hoặc None nếu không có ảnh.
    """
    key = (spec["src"], spec.get("cols"), spec.get("rows"), spec.get("frames"))
    if key in _sheet_cache:
        return _sheet_cache[key]
    im = load_image(spec["src"])
    if im is None:
        _sheet_cache[key] = None
        return None
    cols, rows = spec.get("cols", 6), spec.get("rows", 6)
    W, H = im.get_size()
    cw, ch = W / cols, H / rows
    limit = min(spec.get("max", SPRITE_MAX), SPRITE_MAX)
    k = min(1.0, limit / max(cw, ch))
    tw, th = max(1, round(cw * k)), max(1, round(ch * k))
    total = cols * rows
    count = min(spec.get("frames") or total, total)

    def cut(n):
        c, r = n % cols, n // cols
        sx, sy = round(c * cw), round(r * ch)
        w, h = round((c + 1) * cw) - sx, round((r + 1) * ch) - sy
        sub = im.subsurface((sx, sy, w, h))
        return pygame.transform.smoothscale(sub, (tw, th)) if k < 1 else sub.copy()

    frames = [cut(n) for n in range(count)]
    if not spec.get("frames"):   # tự bỏ ô trống ở cuối
        while len(frames) > 1 and frames[-1].get_bounding_rect().width == 0:
            frames.pop()
    _sheet_cache[key] = frames
    return frames


def scaled(surf, w, h, flip=False):
    """Bản co của khung (cache theo kích thước) để vẽ nhanh mỗi frame."""
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    key = (id(surf), w, h, flip)
    s = _scaled_cache.get(key)
    if s is None:
        s = pygame.transform.smoothscale(surf, (w, h))
        if flip:
            s = pygame.transform.flip(s, True, False)
        if len(_scaled_cache) > 6000:
            _scaled_cache.clear()
        _scaled_cache[key] = s
    return s


def background(map_def, size):
    """Ảnh nền đã phủ kín khung `size` (cover), cache theo map + kích thước."""
    key = ("bg", map_def["id"], size)
    if key in _scaled_cache:
        return _scaled_cache[key]
    im = load_image(map_def["bg"], alpha=False)
    if im is None:
        s = pygame.Surface(size)
        s.fill((134, 191, 59))
    else:
        W, H = im.get_size()
        k = max(size[0] / W, size[1] / H)
        w, h = round(W * k), round(H * k)
        big = pygame.transform.smoothscale(im, (w, h))
        s = pygame.Surface(size)
        s.blit(big, ((size[0] - w) // 2, (size[1] - h) // 2))
    _scaled_cache[key] = s
    return s
