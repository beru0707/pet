"""Điều khiển cảm ứng: cần di chuyển ảo (joystick) + nút đánh + nút nhảy.

Dùng được cả bằng chuột lẫn ngón tay (nhiều ngón cùng lúc: một ngón giữ cần, ngón kia bấm nút).
Phím WASD / Enter / Space vẫn dùng song song (xem Game.move_vec).
"""
import math
import pygame

JOY_R = 78          # bán kính vòng ngoài của cần
JOY_DEAD = 0.25     # vùng chết ở giữa (tỉ lệ)


class Touch:
    def __init__(self, win):
        self.W, self.H = win
        self.joy_c = (118, self.H - 112)
        self.atk_c, self.atk_r = (self.W - 92, self.H - 108), 48
        self.jump_c, self.jump_r = (self.W - 196, self.H - 70), 36
        self.on = True            # Game bật / tắt theo chế độ
        self.show_jump = True
        self.vec = (0.0, 0.0)
        self.knob = (0.0, 0.0)
        self.joy_id = None
        self.btn_ids = {}         # id con trỏ -> "atk" | "jump" (đang giữ)
        self._atk = False         # cờ bấm xuống một lần, Game lấy đi bằng pop_atk()
        self._jump = False

    # ---------- truy vấn ----------
    def hit(self, pos):
        """Điểm bấm có nằm trên điều khiển ảo không (để các thao tác khác bỏ qua)."""
        if not self.on:
            return False
        return (self._in(pos, self.joy_c, JOY_R * 1.25) or self._in(pos, self.atk_c, self.atk_r)
                or (self.show_jump and self._in(pos, self.jump_c, self.jump_r)))

    def tracking(self, pid):
        return pid == self.joy_id or pid in self.btn_ids

    def pop_atk(self):
        v, self._atk = self._atk, False
        return v

    def pop_jump(self):
        v, self._jump = self._jump, False
        return v

    @staticmethod
    def _in(pos, c, r):
        return math.hypot(pos[0] - c[0], pos[1] - c[1]) <= r

    # ---------- sự kiện con trỏ ----------
    def handle(self, kind, pid, pos):
        """kind: down | move | up. Trả về True nếu sự kiện thuộc về điều khiển ảo."""
        if not self.on:
            if kind == "up" and self.tracking(pid):
                self.release(pid)
            return False
        if kind == "down":
            if self.joy_id is None and self._in(pos, self.joy_c, JOY_R * 1.25):
                self.joy_id = pid
                self._drive(pos)
                return True
            if self._in(pos, self.atk_c, self.atk_r):
                self.btn_ids[pid] = "atk"
                self._atk = True
                return True
            if self.show_jump and self._in(pos, self.jump_c, self.jump_r):
                self.btn_ids[pid] = "jump"
                self._jump = True
                return True
            return False
        if kind == "move":
            if pid == self.joy_id:
                self._drive(pos)
                return True
            return pid in self.btn_ids
        if kind == "up":
            if self.tracking(pid):
                self.release(pid)
                return True
        return False

    def release(self, pid):
        if pid == self.joy_id:
            self.joy_id = None
            self.vec = (0.0, 0.0)
            self.knob = (0.0, 0.0)
        self.btn_ids.pop(pid, None)

    def reset(self):
        self.joy_id = None
        self.btn_ids.clear()
        self.vec = self.knob = (0.0, 0.0)

    def _drive(self, pos):
        R = JOY_R * 0.7
        dx, dy = pos[0] - self.joy_c[0], pos[1] - self.joy_c[1]
        d = math.hypot(dx, dy)
        if d > R:
            dx, dy = dx * R / d, dy * R / d
        self.knob = (dx, dy)
        on = math.hypot(dx, dy) / R >= JOY_DEAD
        self.vec = (dx / R, dy / R) if on else (0.0, 0.0)

    # ---------- vẽ ----------
    def draw(self, scr, font, key_vec=(0.0, 0.0), atk_label="DANH"):
        if not self.on:
            return
        lay = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        c = self.joy_c
        pygame.draw.circle(lay, (255, 255, 255, 45), c, JOY_R)
        pygame.draw.circle(lay, (255, 255, 255, 110), c, JOY_R, 3)
        # đi bằng phím: núm tự nghiêng theo hướng đi
        kx, ky = self.knob if self.joy_id is not None else (key_vec[0] * JOY_R * 0.7, key_vec[1] * JOY_R * 0.7)
        pygame.draw.circle(lay, (255, 255, 255, 150), (int(c[0] + kx), int(c[1] + ky)), 30)
        for (cx, cy), r, label, key in (
                (self.atk_c, self.atk_r, atk_label, "atk"),
                (self.jump_c, self.jump_r, "NHAY", "jump")):
            if key == "jump" and not self.show_jump:
                continue
            held = key in self.btn_ids.values()
            pygame.draw.circle(lay, (255, 120, 90, 190) if held else (255, 255, 255, 70), (cx, cy), r)
            pygame.draw.circle(lay, (255, 255, 255, 140), (cx, cy), r, 3)
        scr.blit(lay, (0, 0))
        labels = [(self.atk_c, atk_label)] + ([(self.jump_c, "NHAY")] if self.show_jump else [])
        for c, label in labels:
            t = font.render(label, True, (255, 255, 255))
            scr.blit(t, t.get_rect(center=c))
