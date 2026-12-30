# Nexus Game Launcher (v0.3.1)

Trình quản lý & khởi chạy trò chơi tập trung cho laptop Windows — **siêu gọn nhẹ, cuộn mượt 500+ game**, 5 tông màu gaming đổi tức thì, tìm nhanh toàn cục kiểu Spotlight (`Alt+Space`), Game Mode tối ưu laptop, đồng bộ đám mây OneDrive/Google Drive, tự động quét game & launcher khác, và **tự động cập nhật theo GitHub Releases**.

## Tải bản cài đặt Windows (Khuyên dùng)
Tải trực tiếp tại trang **[GitHub Releases](https://github.com/trangtai235/Laucher/releases)**:
- **`NexusGameLauncher-Setup-vX.Y.Z.exe`** — Bộ cài Windows (cài theo user, không cần quyền Admin, dữ liệu game lưu an toàn tại `%LocalAppData%\NexusGameLauncher\data` nên nâng cấp không mất dữ liệu).
- **`NexusGameLauncher-Portable-vX.Y.Z-win64.zip`** — Bản chạy liền (giải nén & mở ngay, dữ liệu lưu cạnh file `.exe`).
- **`SHA256SUMS.txt`** — Mã kiểm tra toàn vẹn file tải về.

## Tự động cập nhật & Phát hành Release mới
- **Kiểm tra & cập nhật trực tiếp trên app:** Bạn có thể mở hộp thoại cập nhật từ bất kỳ đâu:
  - Dòng **`Phiên bản vX.Y.Z`** ngay dưới mục **Cài đặt** trên thanh bên trái — khi chưa có bản mới chỉ hiển thị phiên bản hiện tại gọn nhẹ, và tự chuyển sang xanh ngọc **`Cập nhật mới`** khi có bản mới (vẫn bấm vào để kiểm tra thủ công bất cứ lúc nào).
  - Nút xanh **`Cập nhật vX.Y.Z`** (hoặc **`Cập nhật (+N mới)`**) trên thanh công cụ trên cùng.
  - Mục **Cài đặt → Chung & Giao diện → Kiểm tra & Cập nhật**.
  - Menu chuột phải ở **Khay hệ thống (System Tray) → Kiểm tra cập nhật**.
- **Hỗ trợ cập nhật 1 chạm + tự khởi động lại ở mọi chế độ:**
  - **Bản cài `.exe`:** Tự tải bộ cài, xác thực `SHA256SUMS.txt`, nâng cấp `/SILENT` giữ nguyên toàn bộ thư viện game rồi tự mở lại app.
  - **Bản Portable `.zip`:** Tự tải gói mới, xác thực SHA256, giữ nguyên `data/` & `portable.flag`, thay thế file rồi tự mở lại app.
  - **Mã nguồn Git:** Tự kiểm tra commit mới trên `origin/main` (hiển thị danh sách thay đổi), chạy `git pull --ff-only` và tự khởi động lại app.
  - **Mã nguồn không có `.git`:** Tự tải `zipball` từ Release mới, giải nén đè (bảo toàn `data/` & `.git/`) và tự khởi động lại.
- **Tự động phát hành khi push Git (GitHub Actions):**
  - Mỗi khi bạn tăng `APP_VERSION` trong `nexus/__init__.py` và `git push origin main` — hoặc push tag `git tag v0.0.4 && git push origin v0.0.4` — workflow `.github/workflows/release.yml` sẽ tự chạy test, đóng gói **Setup `.exe` + Portable `.zip` + `SHA256SUMS.txt`** và đăng lên GitHub Releases tự động!

## Chạy từ mã nguồn
```bash
pip install -r requirements.txt
python main.py
```
Hoặc nhấp đúp `NexusLauncher.vbs` (chạy ngầm không hiện cửa sổ console) / `Run_NexusLauncher.bat` (xem log lỗi).

## Build bộ cài Windows trên máy cá nhân
```powershell
pip install pyinstaller
.\build_windows.ps1
```
*(Nếu máy có cài Inno Setup 6, script sẽ xuất thêm `NexusGameLauncher-Setup-vX.Y.Z.exe` cùng Portable `.zip` và `SHA256SUMS.txt` tại `dist\release\`.)*

## Tính năng nổi bật
- **Làm sạch mã nguồn & Tối ưu Supabase Gói Free (v0.3.1):**
  - **Dọn sạch toàn bộ code thừa:** Gỡ bỏ `game_list_row.py`, lớp `GameCard` cũ, hàm `get_theme()`, QSS chết, 5 setting key legacy không còn dùng, bản sao trùng `SUPABASE_SCHEMA_SQL` (510 dòng) và toàn bộ import thừa; bổ sung exclude stdlib không dùng trong PyInstaller spec.
  - **Tối ưu chuyên nghiệp cho Supabase Free Tier (`500 MB` DB / `1 GB` Storage):**
    - **Đồng bộ xóa thật (`cloud_tombstones`):** Xóa game, thư mục hoặc launcher trên máy sẽ tự xóa bản ghi tương ứng trên Supabase khi đồng bộ — không bị "sống lại" và tiết kiệm dung lượng DB.
    - **Đồng bộ `companion_apps` & `preferences`**, tự dọn danh sách thiết bị cũ (giữ 5 thiết bị gần nhất).
    - **Kiểm soát dung lượng Storage chủ động:** Giới hạn Cloud Save ZIP tối ưu **`5 MB`/game**, thêm nút **`Xóa Save Cloud`** và **`Xóa ảnh`**, hiển thị dung lượng ước tính **`~XX KB Cloud`** trong hồ sơ, và dịch thông báo thân thiện khi project Free tạm ngủ (HTTP `540`).
- **Tối ưu hiệu năng 60 FPS, Giao diện chuyên nghiệp & Hệ sinh thái Supabase toàn diện (v0.3.0):**
  - **Hiệu năng siêu mượt:** Cache ảnh không gọi lại `os.stat()` mỗi khung hình, vẽ lại đúng vùng ô thay đổi (`dirty rect`) khi di chuột/chọn game, cache text wrap & bảng màu, truy vấn O(1) & đếm bộ sưu tập 1 vòng trong `MainWindow`, `PRAGMA synchronous=NORMAL` + index lịch sử phiên chơi, giãn nhịp đọc Pin (mỗi 15 giây), TLS Keep-Alive pooling và dấu vân tay SHA-256 bỏ qua đồng bộ thừa khi thư viện chưa đổi.
  - **Giao diện gọn chuẩn laptop (`1320×720` / `1366×768`):** Tinh chỉnh `TopBar` thoáng hơn, `LauncherDock` gọn gàng hiện trọn 5–6 launcher không cắt mép, `DetailPanel` hiển thị đủ **8 nút thao tác** không cần cuộn, viền kính nhẹ trên thẻ game và `QToolTip` đồng bộ giao diện tối.
  - **Khai thác trọn bộ Supabase (`squiwejpnrmbdjnjmepa` — [schema.sql](supabase/schema.sql)):** 7 bảng chuẩn hóa có RLS (`profiles`, `user_folders`, `user_games`, `user_play_sessions`, `user_launchers`, `user_devices`, `game_artwork_catalog`) + **2 bucket Storage riêng tư** (`nexus-media` cho **ảnh đại diện tự nén 128×128 ~10 KB**, `nexus-saves` cho **Cloud Save ZIP ≤ 10 MB**), **huy hiệu cấp độ game thủ (`Lv.X`)**, danh sách thiết bị đồng bộ và kho `game_artwork_catalog` giúp tra ảnh bìa hàng loạt trong 1 request.
- **Tài khoản Nexus & Đồng bộ Backend Chuyên nghiệp (v0.2.0):** Hệ thống **Đăng nhập / Đăng ký / Quên mật khẩu / Đổi mật khẩu** và **Hồ sơ game thủ** (tên hiển thị, giới thiệu, 8 màu avatar) tích hợp ngay trên Sidebar (`AccountDialog`), loại bỏ hoàn toàn các ô cấu hình kỹ thuật khỏi Cài đặt. Vận hành trên **Supabase Auth + Postgres** có **Row Level Security (RLS)** chặt chẽ, **đồng bộ 2 chiều tự động** và vẫn giữ chế độ Khách offline-first SQLite siêu nhẹ.
- **Chuyên nghiệp hóa giao diện & Tiện ích gaming mới (v0.1.0):**
  - **Sửa triệt để lỗi hiển thị UI:** Hết cắt chữ trên hộp thoại Cập nhật (`Mở GitHub` / `Lịch sử phiên bản` chuyển lên thanh phụ phía trên nút hành động); sửa cắt dấu tiếng Việt ở ô nhập & nút (`Chọn...`, `Google`); thêm dấu tích `✓` sắc nét cho `QCheckBox`/checklist, mũi tên `▾` cho `QComboBox`, và thanh trượt **`QSlider` gaming** bo tròn (tất cả vẽ bằng Pillow PNG siêu nhẹ, không cần `QtSvg`).
  - **Tối ưu cho laptop màn hình nhỏ (`1366×768`):** Tự co vừa vùng màn hình làm việc, **tự lưu kích thước / phóng to cửa sổ**, **thu gọn Sidebar (`Ctrl+B` hoặc nút `☰`)**, cuộn ngang `LauncherDock` bằng con lăn chuột không bị cắt mép, ô tìm kiếm thoáng hơn, và bảng `DetailPanel` gọn gàng hiện đủ nút thao tác không cần cuộn.
  - **Ghim game "tủ" lên đầu (`PIN`):** Ghim các game hay chơi nhất luôn đứng đầu danh sách bất kể đang sắp xếp theo tiêu chí nào; hỗ trợ sắp xếp theo **Dung lượng lớn nhất**.
  - **Kéo thả ảnh bìa trực tiếp vào `DetailPanel`:** Thả thẳng file `.jpg`/`.png`/`.webp` vào bảng chi tiết để đổi ảnh bìa trong 1 giây.
  - **Ổ đĩa & Dung lượng game (trong Library Doctor):** Thanh dung lượng trống các ổ `C:\`, `D:\`…, đo dung lượng cài đặt từng game chạy nền (lưu cache DB), mở nhanh thư mục và nút gỡ ứng dụng Windows.
  - **Nhắc nghỉ ngơi theo phiên chơi:** Tùy chọn nhắc nhẹ ở khay hệ thống sau mỗi 45 / 60 / 90 / 120 phút chơi liên tục.
  - **Bảng phím tắt nhanh (`F1`), đếm bộ lọc đang bật (`Lọc (N)` + `Xóa lọc ×`) & tự nhớ mục/thư mục đang xem cuối cùng.**
- **Siêu nhẹ & Tối ưu RAM cho máy yếu (v0.0.9):**
  - **Chế độ Máy yếu (Siêu nhẹ — `Ultra-Lite`):** Bật 1 chạm ngay trên thanh bên (nút **`Siêu nhẹ`**) hoặc trong *Cài đặt → Hiệu năng*. Giới hạn cache ảnh **10 MB / 64 ảnh**, 1 luồng giải mã ảnh, cuộn nhanh không lọc nặng, tắt ảnh nền mờ/banner/tự tải ảnh lúc mở, giảm tần suất polling GPU/CPU/Gamepad.
  - **Ngủ đông RAM tự động khi thu nhỏ xuống khay hệ thống:** Tự xả cache ảnh, ảnh nền, banner, bảng chi tiết, tối ưu bộ nhớ SQLite (`PRAGMA shrink_memory`) và trả RAM working-set về Windows — máy chạy game chỉ còn khoảng **~15–25 MB RAM** và **~0% CPU nền**.
  - **Danh sách ảo hóa (`VirtualGameListView`):** Thay thế hoàn toàn kiểu tạo 1 widget cho mỗi dòng (tránh phình RAM hàng trăm MB khi xem danh sách nhiều game có ảnh bìa lớn), chỉ vẽ các dòng đang hiển thị bằng thumbnail LRU đúng kích thước.
  - **Giải mã ảnh thông minh & SQLite nhẹ:** Dùng JPEG DCT `draft()`, lưu ảnh không kênh alpha ở định dạng `RGB888` (tiết kiệm 25% RAM), kiểm tra tệp ảnh nhanh bằng `os.stat` thay vì mở decode lúc nạp thư viện, lazy-load trang *Trình khởi chạy*, *Thống kê*, *Quick Palette*, và giới hạn cache SQLite 2 MB (`mmap_size=0`).
  - **Hiển thị `Nexus RAM` trực tiếp & nút giải phóng RAM 1 chạm** ngay trên thanh bên và trong *Cài đặt → Hiệu năng*.
- **Giao diện chuẩn Console (v0.0.8):** Ảnh nền **Wallpaper tùy chỉnh** kèm thanh chỉnh **Độ tối / Độ mờ** ngay trong Studio Màu sắc, Banner **"Tiếp tục chơi"** ở đầu trang *Tất cả game*, và chế độ **Toàn màn hình (`F11`)**.
- **Sao lưu Save Game & Thư viện Ảnh chụp (v0.0.8):** Tự nén ZIP xoay vòng 5 bản save khi thoát game (có đồng bộ vào Cloud Sync), khôi phục 1 chạm an toàn (chặn zip-slip), và gallery xem ảnh chụp màn hình kèm Lightbox phóng to.
- **Điều khiển bằng Tay cầm Xbox / XInput (v0.0.8):** Native `xinput1_4.dll` (0 pip) — D-Pad/Stick chọn game, `A` mở game, `B` quay lại, `Y` yêu thích, `LB/RB` chuyển mục & thư mục.
- **Lọc nhanh kết hợp & Sửa lỗi tải nhầm ảnh bìa (v0.0.8):** Thanh lọc nhanh (`Chưa vào thư mục`, `Chưa chơi`, `Đang cày`, `Chơi hàng ngày`, `Đã phá đảo`, `≥ 4★`), bộ lọc khớp tên ảnh thông minh (tránh gán nhầm ảnh cho *Setup/Launcher*) và nút **`Dùng lại icon .exe gốc`**.
- **Discord Rich Presence & Smart Background Throttler (v0.0.8):** Hiện game đang chơi trực tiếp lên Discord qua named pipe (0 pip) và tùy chọn tự hạ ưu tiên CPU các app nền nặng (Chrome/Edge/Wallpaper Engine...) lúc chơi rồi khôi phục khi thoát.
- **5 tông màu gaming + Studio Tùy chỉnh Màu riêng (v0.0.7):** Chọn nhanh *Cyber Nebula*, *Obsidian Gold*, *ROG Crimson*, *Emerald Gaming*, *Nord Dịu Mắt* hoặc mở **`Tùy chỉnh màu...`** để tự phối 5 màu cốt lõi (Accent, Accent 2, Nút Chơi, Nền, Thẻ) kèm xem thử trực tiếp ngay trên app.
- **App chạy kèm & Hồ sơ riêng từng game (v0.0.7):** Gắn ứng dụng tự mở kèm (VD: *Đấu Trường Chân Lý* tự bật *MetaTFT*, tùy chọn tự đóng khi thoát game), chỉnh **ưu tiên CPU** (`Normal` / `Above Normal` / `High`) và gắn **trạng thái chơi** (*Đang cày*, *Chơi hàng ngày*, *Đã phá đảo*, *Để dành*, *Tạm dừng*).
- **Chọn nhiều game (Multi-Select) & Thao tác hàng loạt (v0.0.7):** Giữ `Ctrl`/`Shift` + click hoặc bật nút **`Chọn nhiều`** để đưa hàng loạt game vào thư mục, đổi trạng thái hoặc ẩn game trong 1 chạm.
- **Library Doctor & Bảo vệ Laptop thông minh (v0.0.7):** 1 chạm phát hiện game mất tệp `.exe` & dọn ảnh bìa/icon rác thừa trong *Cài đặt → Thư viện & Cloud*; tự nhắc nhẹ trước khi chơi nếu pin < 20% chưa sạc hoặc RAM > 85%.
- **Kiểm tra cập nhật nền định kỳ & Lịch sử phiên bản (v0.0.7):** Tự kiểm tra mỗi 4 giờ khi chạy ngầm và xem lại lịch sử các bản phát hành ngay trong hộp thoại Cập nhật.
- **Quản lý Thư mục game nâng cao (v0.0.4 → v0.0.5):** Tạo, đổi tên, chọn màu nhận diện, mô tả, **sắp xếp thứ tự thư mục (Lên / Xuống)**, **kéo thả game trực tiếp vào thư mục trên Sidebar**, **chấm màu thư mục ngay trên thẻ game**, xóa thư mục (không làm mất game gốc) và tìm kiếm theo tên thư mục ở cả ô tìm kiếm chính lẫn **`Alt+Space` Quick Palette** (có tab lọc **`Thư mục`** riêng); sao lưu & đồng bộ đầy đủ qua JSON v3 / Cloud Sync.
- **Thống kê giờ chơi & Lịch sử chơi (v0.0.5):** Trang **Thống kê** ngay trên Sidebar hiển thị 4 thẻ KPI tổng quan, **biểu đồ cột giờ chơi theo ngày (7 / 14 / 30 ngày có tooltip)**, **Top game chơi nhiều nhất**, **phân bổ theo nền tảng** và **lịch sử phiên chơi gần đây** (hỗ trợ chơi lại & xóa phiên chơi lỗi).
- **Tự động quét game trên Windows:** Steam (VDF/ACF, legacy & 2025 `librarycache`, bỏ qua `Spacewar` & redistributables), Epic Games, Riot Games (tên tiếng Việt chuẩn & icon riêng từng game), HoYoPlay, Xbox / MS Store (`MicrosoftGame.config`), GOG Galaxy, Ubisoft Connect, EA App, Battle.net, lối tắt Desktop/Start Menu và thư mục game tự chọn.
- **Quản lý các Game Launcher khác:** Thanh **Trình khởi chạy nhanh** và trang riêng **Trình khởi chạy** hỗ trợ Steam, Epic, Riot Client, HoYoPlay, Xbox, GOG, Ubisoft, EA, Battle.net, Minecraft, Roblox, Garena, Wuthering Waves, Itch.io, Playnite, giả lập (BlueStacks, LDPlayer, NoxPlayer, RetroArch, PCSX2, PPSSPP, Dolphin, RPCS3), Discord và NVIDIA App.
- **Hệ thống ảnh bìa bền vững & đa nguồn:** Đọc ảnh an toàn qua Pillow (PNG/JPG/WebP/ICO), ghi nguyên tử, khung banner ngang 16:9 không cắt logo, tự tìm ảnh cục bộ & UWP `AppxManifest.xml`, tải ảnh đa nguồn **Steam + Wikipedia + Apple App Store**.
- **Nhẹ & mượt cho laptop (v0.0.2):**
  - **Virtualized Grid** (`QListView` `IconMode`) + **LRU Async Thumbnail Cache** (tải/resize ảnh ở luồng nền, giới hạn 48 MB RAM) — cuộn mượt kể cả thư viện 200–500+ game.
  - **Global Hotkey (`Alt+Space` / `Ctrl+Shift+G` / `Alt+G`)** bật thanh **Quick Launch Palette** kiểu Spotlight ngay cả khi app ẩn ở System Tray.
  - **Game Mode cho Laptop:** tự giải phóng RAM nền & cache ảnh khi mở game, tùy chọn tự chuyển Windows Power Plan sang *High Performance* (mặc định chỉ khi cắm sạc) và tự khôi phục khi thoát game.
  - **Đồng bộ đám mây qua thư mục (OneDrive / Google Drive / Dropbox):** tự động sao lưu xoay vòng 3 bản `nexus_library_sync.json` và khôi phục 1 chạm.
  - Tìm kiếm debounce 120ms kèm chỉ mục tiền xử lý không dấu, lazy import các hộp thoại phụ để mở app nhanh hơn, tạm dừng theo dõi CPU/RAM/Pin khi ẩn xuống khay hệ thống.

## Phím tắt
| Phím tắt | Chức năng |
| --- | --- |
| `Ctrl + K` / `Ctrl + F` | Focus ô tìm kiếm nhanh |
| `Ctrl + B` | Thu gọn / mở rộng thanh bên (Sidebar) |
| `Ctrl + N` | Thêm game thủ công |
| `F5` | Mở trình quét game tự động |
| `F1` | Mở bảng phím tắt & hướng dẫn nhanh |
| `F11` | Bật / tắt chế độ Toàn màn hình |
| `Ctrl + R` | Quay chọn game ngẫu nhiên |
| `Esc` | Xóa tìm kiếm / đóng bảng chi tiết |

## Chạy kiểm tra tự động
```bash
python -m unittest discover -s tests -v
```
