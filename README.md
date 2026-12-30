# Nexus Game Launcher (v2.1)

Trình quản lý & khởi chạy trò chơi tập trung cho laptop Windows — giao diện tiếng Việt hiện đại, hỗ trợ đổi tông màu tức thì, chống lỗi ảnh, tích hợp quản lý các Game Launcher khác và khởi chạy 1 chạm.

## Yêu cầu
- Windows 10 / 11
- Python 3.10+
- Cài đặt thư viện:
```bash
pip install -r requirements.txt
```

## Cách mở nhanh
- **Khuyến nghị (không hiện cửa sổ console):** Nhấp đúp `NexusLauncher.vbs`
- **Chế độ kiểm tra lỗi:** Nhấp đúp `Run_NexusLauncher.bat` hoặc chạy `python main.py`
- **Tạo lối tắt trên Desktop:** Mở Nexus → **Cài đặt** → **Tạo lối tắt Desktop**

## Tính năng nổi bật
- **5 tông màu gaming chuyển đổi tức thì:** *Cyber Nebula*, *Obsidian Gold*, *ROG Crimson*, *Emerald Gaming*, *Nord Dịu Mắt* (chọn ngay trên thanh trên cùng hoặc trong Cài đặt).
- **Tự động quét game trên Windows:** Steam (VDF/ACF, hỗ trợ cả cấu trúc `librarycache` cũ & mới 2025, bỏ qua `Spacewar` & redistributables), Epic Games, Riot Games (tên tiếng Việt chuẩn cho Liên Minh, Đấu Trường Chân Lý, VALORANT, icon riêng từng game), HoYoPlay (Genshin Impact, Honkai: Star Rail, ZZZ, HI3), Xbox / MS Store (`MicrosoftGame.config`), GOG Galaxy, Ubisoft Connect, EA App, Battle.net, lối tắt Desktop/Start Menu và thư mục game tự chọn (`C:\Games`, `D:\Games`, `E:\Games`, ...).
- **Quản lý các Game Launcher khác:** Thanh **Trình khởi chạy nhanh** trên màn hình chính và trang riêng **Trình khởi chạy** hỗ trợ Steam, Epic, Riot Client, HoYoPlay, Xbox, GOG, Ubisoft, EA, Battle.net, Minecraft, Roblox, Garena, Wuthering Waves, Itch.io, Playnite, giả lập (BlueStacks, LDPlayer, NoxPlayer, RetroArch, PCSX2, PPSSPP, Dolphin, RPCS3), Discord và NVIDIA App — cho phép tự quét, thêm thủ công hoặc kéo thả.
- **Hệ thống ảnh bìa bền vững & đa nguồn:** Đọc ảnh an toàn qua Pillow (`load_safe_pixmap` cho PNG/JPG/WebP/ICO), ghi file nguyên tử, khung hiển thị thông minh giữ nguyên tỷ lệ cho banner ngang 16:9, tự dò ảnh cục bộ & UWP `AppxManifest.xml`, tự tải ảnh bìa đa nguồn (**Steam Store + Wikipedia + Apple App Store**) kèm hỗ trợ alias tiếng Việt & tự bỏ hậu tố `(PBE)` / `Legacy`.
- **Giao diện tiếng Việt chuẩn DPI:** Cỡ chữ cố định theo pixel, tự chia 1–2 dòng an toàn không cắt dấu tiếng Việt ở mọi mức scaling Windows (100%–200%), nút tròn chơi nhanh ngay trên mỗi thẻ.
- **Tìm kiếm không dấu & tiện ích:** Tìm kiếm tức thì (gõ `lien minh` → `Liên Minh Huyền Thoại`), kéo thả `.exe`/`.lnk`/`.url`/thư mục, đếm thời gian chơi thực tế (`psutil`), đánh giá 1–5 sao, ghi chú tự lưu, quay chọn game ngẫu nhiên, System Tray mở nhanh game & launcher gần đây, giám sát live `CPU / RAM / Pin`, xuất/nhập sao lưu JSON.

## Phím tắt
| Phím tắt | Chức năng |
| --- | --- |
| `Ctrl + K` / `Ctrl + F` | Focus ô tìm kiếm nhanh |
| `Ctrl + N` | Thêm game thủ công |
| `F5` | Mở trình quét game tự động |
| `Ctrl + R` | Quay chọn game ngẫu nhiên |
| `Esc` | Xóa tìm kiếm / đóng bảng chi tiết |

## Cấu trúc dự án
```text
.
├── main.py                    # Điểm khởi chạy (single-instance IPC, HiDPI, icon taskbar)
├── NexusLauncher.vbs          # Chạy ngầm không hiện cửa sổ console
├── Run_NexusLauncher.bat      # Chạy kèm console để debug
├── requirements.txt
├── nexus/
│   ├── config.py              # Cấu hình nền tảng, danh mục launcher, settings mặc định
│   ├── models.py              # Dataclass Game, GameLauncherApp, PlaySession, ...
│   ├── database.py            # SQLite (WAL) + migration + xuất/nhập JSON
│   ├── icon_extractor.py      # Trích xuất icon Win32/ICO + đọc ảnh an toàn qua Pillow
│   ├── artwork_fetcher.py     # Tìm & tải ảnh đa nguồn (Steam, Wikipedia, App Store)
│   ├── launcher.py            # Khởi chạy game & theo dõi thời gian chơi qua psutil
│   ├── monitor.py             # Giám sát live CPU / RAM / Pin
│   ├── scanners/              # Bộ quét game & launcher Windows
│   └── ui/                    # Hệ thống 5 theme, FlowLayout, widgets, dialogs, tray
└── tests/                     # 23 unit & integration tests + script render kiểm tra UI
```

## Chạy kiểm tra tự động
```bash
python -m unittest discover -s tests -v
```

> Lưu ý: Thư mục `data/` (chứa cơ sở dữ liệu `library.db`, ảnh bìa và icon cá nhân) được tự động tạo khi chạy và đã được đưa vào `.gitignore` để không lộ dữ liệu riêng khi đẩy lên Git.
