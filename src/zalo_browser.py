import time
from pathlib import Path
from typing import Dict, Any

from src.zalo_pairing import SESSION_DIR, _safe_print


def raise_if_profile_in_use(error: Exception) -> None:
    if "opening in existing browser session" in str(error).casefold():
        raise RuntimeError(
            "Profile Zalo đang được Chrome hoặc Edge sử dụng. "
            "Hãy đóng cửa sổ Zalo Web và chờ trình duyệt thoát hẳn trước khi thử lại."
        ) from error


def get_browser_context(p, headless: bool = False):
    """Khởi chạy trình duyệt đáng tin cậy: ưu tiên Chrome/Edge thật của máy tính để tránh bị Windows chặn."""
    base_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]

    # 1. Thử dùng Google Chrome chính thức trên máy
    try:
        return p.chromium.launch_persistent_context(
            user_data_dir=str(SESSION_DIR),
            channel="chrome",
            headless=headless,
            viewport={"width": 1600, "height": 1080},
            args=base_args,
        )
    except Exception as e_chrome:
        raise_if_profile_in_use(e_chrome)
        _safe_print(
            f"Không thể mở Chrome: {e_chrome}. Đang thử Microsoft Edge..."
        )

    # 2. Thử dùng Microsoft Edge chính thức trên máy
    try:
        return p.chromium.launch_persistent_context(
            user_data_dir=str(SESSION_DIR),
            channel="msedge",
            headless=headless,
            viewport={"width": 1600, "height": 1080},
            args=base_args,
        )
    except Exception as e_edge:
        raise_if_profile_in_use(e_edge)
        _safe_print(
            f"Không thể mở Edge: {e_edge}. Đang thử Chromium mặc định..."
        )

    # 3. Fallback dùng Chromium mặc định
    try:
        return p.chromium.launch_persistent_context(
            user_data_dir=str(SESSION_DIR),
            headless=headless,
            viewport={"width": 1600, "height": 1080},
            args=base_args,
        )
    except Exception as e_chromium:
        raise_if_profile_in_use(e_chromium)
        raise


def dismiss_popups(page) -> None:
    """Tự động đóng các popup thông báo, đồng bộ thường gặp của Zalo Web."""
    for text in ["Để sau", "Bỏ qua", "Đóng", "Không phải bây giờ", "Sau"]:
        try:
            elem = page.locator(f"button:has-text('{text}'), div:has-text('{text}')").first
            if elem.count() > 0 and elem.is_visible():
                elem.click(timeout=1500)
                time.sleep(0.5)
        except Exception:
            pass


def launch_zalo_login() -> Dict[str, Any]:
    """
    Mở trình duyệt có giao diện để người dùng quét mã QR đăng nhập Zalo Web.
    Session đăng nhập sẽ được tự động lưu lại trong thư mục data/zalo_session.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"success": False, "message": "Playwright chưa được cài đặt."}

    try:
        with sync_playwright() as p:
            browser = get_browser_context(p, headless=False)
            try:
                page = browser.pages[0] if len(browser.pages) > 0 else browser.new_page()
                page.goto("https://chat.zalo.me", wait_until="domcontentloaded", timeout=45000)

                _safe_print("Đang chờ người dùng quét mã QR Zalo...")

                # Chờ người dùng quét QR và VÀO HẲN BÊN TRONG MÀN HÌNH CHAT (tối đa 120s)
                is_logged_in = False
                for _ in range(60):
                    time.sleep(2)

                    if page.is_closed():
                        break

                    try:
                        is_inside_chat = (
                            page.locator("#contact-search-input").count() > 0 or
                            page.locator("input[placeholder*='Tìm kiếm']").count() > 0 or
                            page.locator(".zl-avatar").count() > 0 or
                            page.locator("#nav_tabs").count() > 0 or
                            page.locator(".nav-tabs").count() > 0 or
                            page.locator(".conv-item").count() > 0 or
                            page.locator(".left-sidebar").count() > 0 or
                            page.locator("#chat-input").count() > 0
                        )
                        if is_inside_chat:
                            is_logged_in = True
                            _safe_print(
                                "Đã phát hiện vào màn hình chat Zalo! "
                                "Giữ trình duyệt mở để bạn đồng bộ tin nhắn lần đầu; hãy tự đóng cửa sổ trình duyệt sau khi đồng bộ xong."
                            )
                            break
                    except Exception:
                        continue

                # Giữ trình duyệt mở tối đa 10 phút để người dùng xác nhận và chờ Zalo Web đồng bộ tin nhắn xong
                if is_logged_in:
                    for _ in range(300):
                        try:
                            if page.is_closed() or len(browser.pages) == 0:
                                break
                        except Exception:
                            break
                        time.sleep(2)
            finally:
                browser.close()

            if is_logged_in:
                return {"success": True, "message": "Đăng nhập Zalo Web thành công! Phiên làm việc đã được lưu."}
            else:
                return {"success": False, "message": "Chưa hoàn tất quét mã QR hoặc cửa sổ đã bị đóng."}
    except Exception as e:
        return {"success": False, "message": f"Lỗi khởi chạy Zalo: {str(e)}"}
