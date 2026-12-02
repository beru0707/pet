"""Lưu tiến trình: localStorage khi chạy trên web (pygbag), file JSON khi chạy máy."""
import json, sys
from .config import SAVE_KEY, ROOT

_WEB = sys.platform == "emscripten"
_FILE = ROOT / "petsave.json"


def load():
    try:
        if _WEB:
            import platform
            raw = platform.window.localStorage.getItem(SAVE_KEY)
            return json.loads(raw) if raw else {}
        return json.loads(_FILE.read_text("utf-8")) if _FILE.exists() else {}
    except Exception as e:
        print("[SAVE] lỗi đọc:", e)
        return {}


def store(data):
    try:
        raw = json.dumps(data)
        if _WEB:
            import platform
            platform.window.localStorage.setItem(SAVE_KEY, raw)
        else:
            _FILE.write_text(raw, "utf-8")
    except Exception as e:
        print("[SAVE] lỗi ghi:", e)
