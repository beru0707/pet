# Chiến Thú Hỗn Chiến – Khu Vườn Tiến Hóa

Game 2D pixel-art viết bằng **Python (pygame-ce)**: nuôi pet trong khu vườn nhiều map, rồi cho pet vào trận đánh quái theo đợt.
Chạy được trên máy (`python main.py`) và trên trình duyệt (đóng gói bằng `pygbag`).

> Bản JavaScript cũ (HTML + canvas) đã được gỡ khỏi nhánh chính; vẫn xem được trong lịch sử git.

## 1. Chạy game

```bash
pip install -r requirements.txt      # pygame-ce, pygbag
python main.py                       # chơi trên máy
pygbag --archive .                   # đóng gói web -> build/web.zip (itch.io, GitHub Pages, host tĩnh...)
pygbag .                             # hoặc chạy thử bản web ở http://localhost:8000
```

### Đăng web (GitHub Pages)

Repo có sẵn workflow `.github/workflows/pages.yml`: mỗi lần có thay đổi ở `main`, GitHub tự build bằng pygbag và đăng lên Pages.
Bật một lần: **Settings -> Pages -> Build and deployment -> Source = "GitHub Actions"**. Sau đó game chạy ở `https://<tên-tài-khoản>.github.io/pet/`
(xem tiến độ ở tab **Actions**). Lần đầu mở trang cần bấm một lần vào màn hình để trình duyệt cho phép chạy.

Tiến trình (cấp, EXP, map, vị trí pet) lưu vào `petsave.json` khi chạy trên máy, vào `localStorage` khi chạy trên web.
Xóa `petsave.json` (hoặc đổi `SAVE_KEY` trong `petgame/config.py`) để chơi lại từ đầu.

## 2. Cách chơi

| Chế độ | Việc làm được |
|---|---|
| **Khu vườn** | Bấm pet để chọn; bấm chỗ trống để pet đi tới (map dạng ô tự tìm đường vòng vật cản, lên xuống bằng cầu thang và cầu). WASD / mũi tên / cần ảo để tự điều khiển; Space (hoặc nút NHAY) nhảy; Enter (hoặc nút DANH) tung đòn. Pet không được chọn tự đi lang thang: ghé cửa nhà, gốc cây, chỗ xa hoặc đứng cạnh pet khác. |
| **Toàn cảnh** | Nút "Toan canh": mọi map hiện thành lưới thu nhỏ (pet vẫn chạy thật). Kéo pet sang map khác, bấm tên map để vào map đó. |
| **Chọn đội** | Nút "Chien dau": chọn tối đa `BATTLE_CFG["maxPets"]` pet. |
| **Chuẩn bị** | Pet đã chọn được thả sẵn vào map chiến đấu. Kéo thẻ pet ở thanh dưới vào map để đặt chỗ; bấm thẻ để thả / thu hồi. |
| **Trận đánh** | Đánh theo đợt (`BATTLE_CFG["waves"]`). Pet tự đánh (nút "Tu dong" bật / tắt). Bấm một pet để tự điều khiển: cần ảo / WASD đi, bấm đất để đi tới, nút DANH / Enter tung đòn. Tốc độ x1 / x2 / x4. Thắng hoặc thua đều nhận EXP. |
| **Kết quả** | Bảng EXP và lên cấp; thoát về khu vườn, pet trở lại map và vị trí cũ. |

Điều khiển cảm ứng (cần ảo, nút DANH, nút NHAY) hiện ở khu vườn và trong trận, dùng được bằng cả ngón tay lẫn chuột; có thể giữ cần và bấm nút cùng lúc.

## 3. Cấu trúc

```
main.py                 điểm vào (vòng lặp async, chạy được trên máy và pygbag)
petgame/
  config.py             kích thước thế giới, MAPS, BATTLE_CFG, LEVEL_CFG, PET_BATTLE; nạp JSON thú / quái
  data/pets.json        định nghĩa + hoạt ảnh từng pet
  data/enemies.json     định nghĩa + hoạt ảnh từng loại quái
  assets.py             nạp ảnh, cắt sprite sheet, cache ảnh đã co, ảnh nền
  sprites.py            Actor: hoạt ảnh + vẽ (thú, quái)
  tilemap.py            map dạng ô: dựng lớp, va chạm, tìm đường (A*), đi lang thang, vẽ cây / nhà xếp theo trục y
  touch.py              cần ảo + nút DANH / NHAY
  save.py               lưu tiến trình (file JSON hoặc localStorage)
  game.py               vòng lặp game, các chế độ, vẽ
Character/<TÊN>/        sprite sheet của pet        Enemy/<TÊN>/   sprite sheet của quái
assets/background/      ảnh nền từng map            assets/maps/   tilemap (JSON Sprite Fusion) + tileset
```

## 4. Các thông số hay chỉnh

| Muốn chỉnh | Sửa ở đâu |
|---|---|
| Thêm / bớt map | `MAPS` trong `petgame/config.py` (bỏ ảnh vào `assets/background/`). Map đầu tiên là map mở lúc đầu |
| Biến một map thành map dạng ô | Thêm `"tilemap"` (JSON Sprite Fusion) và `"tileset"` vào dòng của map. Luật va chạm ở `TM_CFG` trong `petgame/tilemap.py` |
| Map chiến đấu, số pet tối đa, các đợt, HP tăng mỗi đợt | `BATTLE_CFG` |
| EXP mỗi trận, EXP lên cấp, % tăng HP / sát thương mỗi cấp, cấp tối đa | `LEVEL_CFG`, `pet_exp_need` |
| Máu, sát thương, tầm đánh, thời gian hồi của pet | `PET_BATTLE_DEFAULT`, `PET_BATTLE` (ghi đè theo tên pet) |
| Loại quái: máu, sát thương, tốc độ, tầm, hoạt ảnh | `petgame/data/enemies.json` |
| Thêm pet, cỡ pet, hoạt ảnh pet | `petgame/data/pets.json` (`defs` + `anim`), chép thư mục sprite vào `Character/` |
| Tốc độ đi của pet | `KEY_SPEED_WALK`, `SELECTED_SPEED_MUL` trong `config.py`; `stride` của hoạt ảnh `walk` trong JSON |
| Đi lang thang trên map dạng ô (xác suất, trọng số, thời gian nghỉ) | `TM_CFG["wander"]` |
| Kích thước cửa sổ, vùng thế giới hiển thị | `WIN`, `CW`, `CH` |

Mỗi hoạt ảnh trong JSON là `{src, cols, rows, max, frames?, fps?, scale?, dx?, dy?, stride?}`: lưới sprite sheet `cols` x `rows` (mặc định 6x6), `max` là cạnh dài tối đa của một khung sau khi thu nhỏ (tiết kiệm RAM), `dx` / `dy` chỉnh vị trí đứng theo phần chiều cao khung.

## 5. Lưu ý

- Font mặc định của pygame không có dấu tiếng Việt nên chữ trên giao diện là không dấu. Muốn có dấu, thêm một file `.ttf` hỗ trợ tiếng Việt vào repo rồi nạp bằng `pygame.font.Font("duong-dan.ttf", cỡ)` trong `Game.__init__`.
- Map chiến đấu (`BATTLE_CFG["map"]`) nên là map thường (ảnh nền): quái chưa biết tìm đường trên map dạng ô.
- Ở chế độ toàn cảnh, map dạng ô chỉ hiện nền (không hiện cây và nhà).
- Chỉ vào được web qua máy chủ (pygbag / itch.io / GitHub Pages); mở `file://` sẽ không nạp được ảnh.
- Toàn bộ ảnh dùng định dạng WebP (sprite và tileset nén không mất dữ liệu, ảnh nền Jura nén chất lượng 92) để bản web tải nhanh. Thêm ảnh PNG mới thì đổi sang WebP trước, ví dụ `python -c "from PIL import Image; Image.open('a.png').save('a.webp', lossless=True, quality=100, method=6)"`, rồi ghi đường dẫn `.webp` vào JSON / `MAPS`.

## 6. Hướng cải tiến gợi ý

- Skill 2, 3 (phím `2`, `3` và nút trên cảm ứng); thêm loại quái, boss cuối đợt, quái biết tìm đường trên map dạng ô.
- Chọn mục tiêu ưu tiên cho tự động đánh (yếu nhất, gần nhất, mạnh nhất).
- Âm thanh, rung màn hình khi trúng đòn, hiệu ứng khi quái chết.
- Menu danh sách pet / map (thu hồi pet về danh sách, xem chi tiết chỉ số).
- Font tiếng Việt có dấu.

## Giao diện

Giao diện vẽ bằng pygame (`petgame/ui.py`) theo bản gốc faceko123/pet: menu khung gỗ 3 tab (pet / map / cài đặt), màn chọn pet, thanh chuẩn bị, HUD, bảng cài đặt trong trận, bảng kết quả, cần ảo và nút ⚔️ / 🦘.
Font: Fredoka (ký tự thiếu tiếng Việt dùng Baloo 2), cả hai theo giấy phép SIL OFL, file trong `assets/fonts/`. Icon emoji dựng sẵn thành webp ở `assets/ui/ic_*.webp`.
