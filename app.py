import streamlit as st
import csv
import html
import io
import json
import time
import importlib
from pathlib import Path
import config
import src.database
import src.local_processor
import src.google_sheets
import src.workflow
import src.zalo_collector

from datetime import datetime
from config import load_config, save_config, DEFAULT_CONFIG
from src.database import (
    assign_pending_room_images,
    attach_images_to_room_for_message,
    dismiss_pending_room_images,
    dismiss_all_pending_room_images,
    get_pending_room_images,
    get_statistics,
    get_rooms,
    get_room_options_fast,
    remove_pending_room_image,
    save_pending_room_images,
    save_uploaded_room_images,
    remove_room_image,
    delete_room_local_images,
    delete_room,
    delete_all_rooms,
    update_room,
    get_room_by_id,
    init_db,
    auto_heal_missing_room_images,
    get_last_scan_time,
    set_last_scan_time,
    clear_last_scan_time,
    format_vietnam_datetime,
    VIETNAM_TIMEZONE,
    create_scan_session,
    update_scan_session,
    get_scan_sessions,
)
from src.workflow import process_single_message, get_services, get_studio_sheets_service
from src.google_sheets import (
    APPS_SCRIPT_SAMPLE,
    STUDIO_APPS_SCRIPT_SAMPLE,
    GoogleSheetsSync,
    _normalize_drive_folder_id,
)
from src.zalo_collector import ZaloCollector

# Thiết lập trang giao diện
st.set_page_config(
    page_title="Hệ thống Auto Phòng Trọ: Zalo -> Google Sheets",
    page_icon="🏡",
    layout="wide",
    initial_sidebar_state="expanded"
)


def _ensure_streamlit_ws_queue_capacity(min_capacity: int = 10000) -> None:
    """Nâng giới hạn hàng đợi gửi WebSocket của Streamlit 1.67+ (mặc định 500 gói tin)
    để hiển thị trọn vẹn danh sách hàng trăm phòng trong 1 lần quét mà không bị ngắt session ngầm."""
    try:
        import streamlit.web.server.starlette.starlette_server_config as _ssc
        import streamlit.web.server.starlette.starlette_websocket as _sws

        if getattr(_ssc, "WEBSOCKET_MAX_SEND_QUEUE_SIZE", 0) < min_capacity:
            _ssc.WEBSOCKET_MAX_SEND_QUEUE_SIZE = min_capacity
        if getattr(_sws, "WEBSOCKET_MAX_SEND_QUEUE_SIZE", 0) < min_capacity:
            _sws.WEBSOCKET_MAX_SEND_QUEUE_SIZE = min_capacity
    except Exception:
        pass
    try:
        from streamlit import runtime as _st_runtime

        if _st_runtime.exists():
            rt = _st_runtime.get_instance()
            session_mgr = getattr(rt, "_session_mgr", None)
            if session_mgr is not None and hasattr(session_mgr, "list_active_sessions"):
                for active_info in session_mgr.list_active_sessions():
                    send_q = getattr(getattr(active_info, "client", None), "_send_queue", None)
                    if send_q is not None and 0 < getattr(send_q, "_maxsize", 0) < min_capacity:
                        send_q._maxsize = min_capacity
    except Exception:
        pass


_ensure_streamlit_ws_queue_capacity(10000)

# Custom CSS cho giao diện hiện đại, chuyên nghiệp
st.markdown("""
<style>
    .main-header {
        font-size: 26px;
        font-weight: 700;
        color: #1E3A8A;
        margin-bottom: 5px;
    }
    .sub-header {
        font-size: 15px;
        color: #64748B;
        margin-bottom: 20px;
    }
    .metric-card {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 15px;
        text-align: center;
    }
    .badge-ok {
        background-color: #DEF7EC;
        color: #03543F;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 12px;
        font-weight: 600;
    }
    .badge-warn {
        background-color: #FEF08A;
        color: #713F12;
        padding: 4px 10px;
        border-radius: 12px;
        font-size: 12px;
        font-weight: 600;
    }
    .stButton>button {
        border-radius: 8px;
        font-weight: 600;
    }
</style>
""", unsafe_allow_html=True)

@st.dialog("🖼️ Xem ảnh phòng phóng to", width="large")
def show_room_image_dialog(resolved_path: str, room_title: str = ""):
    if room_title:
        st.markdown(f"**Phòng:** `{room_title}`")
    path_obj = Path(resolved_path)
    if path_obj.is_file():
        st.image(str(path_obj), width='stretch')
    else:
        st.error("Không tìm thấy tệp ảnh trên máy tính.")

# Khởi tạo dữ liệu (chỉ chạy một lần khi bắt đầu phiên làm việc để tối ưu tốc độ)
if "initialized" not in st.session_state:
    init_db()
    try:
        auto_heal_missing_room_images()
    except Exception:
        pass
    st.session_state["initialized"] = True
config = load_config()

# Sidebar: Trạng thái kết nối & Thông tin
with st.sidebar:
    st.image("https://img.icons8.com/fluency/96/real-estate.png", width=70)
    st.markdown("### ⚙️ Trạng Thái Kết Nối")
    
    st.markdown(
        "🧩 **Bóc tách cục bộ**: <span class='badge-ok'>Sẵn sàng</span>",
        unsafe_allow_html=True,
    )

    # Check Sheets
    if config.get("google_sheets_webhook_url") or config.get("google_sheets_spreadsheet_id"):
        st.markdown("📊 **Sheets Dữ Liệu**: <span class='badge-ok'>Sẵn sàng</span>", unsafe_allow_html=True)
    else:
        st.markdown("📊 **Sheets Dữ Liệu**: <span class='badge-warn'>Chưa cấu hình</span>", unsafe_allow_html=True)

    if config.get("studio_google_sheets_webhook_url") or config.get("studio_google_sheets_spreadsheet_id"):
        st.markdown("✍️ **Sheets Studio & Drive**: <span class='badge-ok'>Sẵn sàng</span>", unsafe_allow_html=True)
    else:
        st.markdown("✍️ **Sheets Studio & Drive**: <span class='badge-warn'>Chưa cấu hình</span>", unsafe_allow_html=True)

    st.divider()
    st.markdown("#### 📌 Nhóm Zalo Đang Theo Dõi:")
    target_groups = config.get("zalo_target_groups", [])
    for g in target_groups:
        st.markdown(f"- 👥 {g}")

    st.divider()
    st.caption("Auto Phòng Trọ v1.0 • Phát triển cho Windows")

# Header chính
st.markdown('<div class="main-header">🏡 HỆ THỐNG TỰ ĐỘNG HÓA PHÒNG TRỌ</div>', unsafe_allow_html=True)
st.markdown('<div class="sub-header">Tự động quét tin Zalo ➔ Bóc tách & Chuẩn hóa bằng AI ➔ Đẩy Google Sheets & Studio</div>', unsafe_allow_html=True)

def _fmt_session_label(s: dict) -> str:
    raw = s.get("label") or s.get("started_at") or ""
    try:
        if "T" in raw or (len(raw) > 10 and "-" in raw[:10] and raw[4] == "-"):
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            raw = dt.astimezone(VIETNAM_TIMEZONE).strftime("%d/%m/%Y %H:%M")
        elif len(raw) > 16:
            raw = raw[:16]
    except Exception:
        pass
    return f"{raw} ({s.get('rooms_count', 0)} phòng)"


# Tabs (bật on_change="rerun" để chỉ render tab đang mở, tránh nghẽn WebSocket sau khi quét)
tab1, tab2, tab3, tab4 = st.tabs(
    [
        "📊 Bàn Điều Khiển & Nhập Tin",
        "✍️ Studio Duyệt & Đăng Bài",
        "📋 Dữ Liệu Phòng Trọ",
        "⚙️ Cài Đặt Hệ Thống",
    ],
    key="main_navigation_tabs",
    on_change="rerun",
)

# ----------------- TAB 1: BÀN ĐIỀU KHIỂN & NHẬP TIN -----------------
if tab1.open is not False:
  with tab1:
    stats = get_statistics()
    
    # 4 thẻ thống kê
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        metric_scanned = st.empty()
        metric_scanned.metric(
            label="📥 Tin nhắn đã quét (1 lần quét)",
            value=st.session_state.get("last_scan_messages", 0),
        )
    with col2:
        metric_rooms = st.empty()
        metric_rooms.metric(
            label="🏡 Phòng bóc tách (1 lần quét)",
            value=st.session_state.get("last_scan_rooms", 0),
        )
    with col3:
        st.metric(label="📊 Đã đồng bộ Sheet", value=stats["sheets_synced"])
    with col4:
        st.metric(label="🏠 Tổng phòng đã lưu", value=stats["total_rooms"])

    st.markdown("---")

    c_left, c_right = st.columns([1, 1])

    with c_left:
        st.subheader("⚡ Tự Động Quét Tin Nhóm Zalo")
        st.write("Quét tin nhắn mới nhất từ các nhóm phòng trọ đã cấu hình qua trình duyệt Zalo Web.")
        
        btn_login_zalo = st.button("🔑 1. Mở Zalo Web Quét Mã QR (Chỉ làm 1 lần)")
        if btn_login_zalo:
            collector = ZaloCollector(headless=False)
            with st.spinner("Đang mở Zalo Web. Hãy quét mã QR trên điện thoại..."):
                res = collector.launch_for_login()
            if res["success"]:
                st.info(res["message"])
            else:
                st.error(res["message"])

        global_scan_time = get_last_scan_time()
        target_groups = config.get("zalo_target_groups", [])
        group_scan_times = [t for g in target_groups if (t := get_last_scan_time(g)) is not None]
        last_scan_time = max(group_scan_times) if group_scan_times else global_scan_time
        if global_scan_time and last_scan_time and global_scan_time > last_scan_time:
            last_scan_time = global_scan_time
        oldest_group_time = min(group_scan_times) if group_scan_times else None
        if last_scan_time:
            lag_note = ""
            if oldest_group_time and oldest_group_time < last_scan_time:
                lag_note = f" (nhóm cũ nhất: `{format_vietnam_datetime(oldest_group_time.isoformat())}`)"
            st.info(
                f"🕒 **Mốc thời gian lần quét trước**: `{format_vietnam_datetime(last_scan_time.isoformat())}`{lag_note}  \n"
                "👉 *Hệ thống sẽ chỉ quét các tin mới phát sinh sau mốc của từng nhóm (tránh quét lại tin cũ).*"
            )
        else:
            st.caption("ℹ️ *Chưa có mốc quét trước đó. Lần quét đầu tiên sẽ quét các tin nhắn mới nhất.*")

        col_btn, col_opt = st.columns([2, 1])
        with col_btn:
            btn_scan = st.button("🔄 2. Bắt Đầu Quét Các Nhóm Zalo Ngay", type="primary")
        with col_opt:
            force_rescan = st.checkbox(
                "Quét lại cả tin cũ",
                value=False,
                help="Bỏ qua mốc thời gian lần quét trước và quét lại toàn bộ tin nhắn."
            )
        with st.expander("⚙️ Tùy chọn mốc thời gian quét"):
            default_dt = last_scan_time or datetime.now(VIETNAM_TIMEZONE)
            col_date, col_time = st.columns(2)
            with col_date:
                picked_date = st.date_input(
                    "Chọn ngày/tháng/năm",
                    value=default_dt.date(),
                    format="DD/MM/YYYY",
                    key="custom_scan_date",
                )
            with col_time:
                picked_time = st.time_input(
                    "Chọn giờ/phút",
                    value=default_dt.time().replace(second=0, microsecond=0),
                    step=60,
                    key="custom_scan_time",
                )
            col_save, col_clear = st.columns(2)
            with col_save:
                if st.button("💾 Đặt mốc quét theo thời gian đã chọn"):
                    custom_dt = datetime.combine(picked_date, picked_time).replace(
                        tzinfo=VIETNAM_TIMEZONE
                    )
                    set_last_scan_time("__global__", custom_dt, allow_rollback=True)
                    for g in config.get("zalo_target_groups", []):
                        set_last_scan_time(g, custom_dt, allow_rollback=True)
                    st.success(
                        f"Đã đặt mốc thời gian quét thành `{format_vietnam_datetime(custom_dt.isoformat())}`!"
                    )
                    time.sleep(1)
                    st.rerun()
            with col_clear:
                if last_scan_time and st.button("🗑️ Xóa mốc quét (Quét lại từ đầu)"):
                    clear_last_scan_time()
                    st.success("Đã xóa mốc thời gian quét! Lần quét tiếp theo sẽ bắt đầu lại từ đầu.")
                    time.sleep(1)
                    st.rerun()

        if btn_scan:
            scan_started_at = datetime.now(VIETNAM_TIMEZONE)
            scan_status = st.status("Đang kết nối Zalo Web và đọc tin nhắn từ các nhóm...", expanded=False)
            scan_stats = {
                "scanned": 0,
                "success": 0,
                "skipped": 0,
                "seen": set(),
                "outcomes": {},
                "images_saved": 0,
                "pending_image_groups": 0,
            }
            deferred_image_messages = []
            deferred_unmatched_messages = []
            defer_images_until_scan_complete = False
            # Tạo một session mới để theo dõi lần quét này
            current_scan_session_id = create_scan_session(
                label=scan_started_at.strftime("%d/%m/%Y %H:%M:%S")
            )

            def process_scanned_message(message):
                result = process_single_message(
                    raw_text=message["raw_text"],
                    group_name=message["group_name"],
                    sender=message.get("sender", "Zalo"),
                    images=(
                        []
                        if defer_images_until_scan_complete
                        else message.get("images", [])
                    ),
                    auto_sync_sheets=False,
                    auto_post=config.get("auto_publish", False),
                    scan_session_id=current_scan_session_id,
                    cli_msg_id=message.get("cli_msg_id", ""),
                    is_repost=bool(message.get("_is_repost", False)),
                )
                if defer_images_until_scan_complete and message.get("images"):
                    deferred_image_messages.append(
                        {
                            **message,
                            "images": list(message["images"]),
                        }
                    )
                cli_id_key = str(message.get("cli_msg_id") or "").strip()
                message_key = (
                    (message["group_name"], f"cli:{cli_id_key}")
                    if cli_id_key
                    else (message["group_name"], message["raw_text"])
                )
                if message_key not in scan_stats["seen"]:
                    scan_stats["seen"].add(message_key)
                    scan_stats["scanned"] += 1
                    if not defer_images_until_scan_complete:
                        scan_stats["images_saved"] += sum(
                            1
                            for image in message.get("images", [])
                            if isinstance(image, dict) and image.get("path")
                        )
                is_duplicate = "đã tồn tại" in result.get("message", "").casefold()
                is_skipped = result.get("skipped", False)
                previous_outcome = scan_stats["outcomes"].get(message_key)
                succeeded = (
                    result.get("success", False)
                ) or (
                    is_duplicate and previous_outcome is not False
                )
                scan_stats["outcomes"][message_key] = succeeded
                scan_stats["success"] = sum(scan_stats["outcomes"].values())
                scan_stats["skipped"] = scan_stats["scanned"] - scan_stats["success"]
                if succeeded or is_skipped:
                    message.pop("processing_error", None)
                else:
                    message["processing_error"] = (
                        result.get("message", "") or "Không xử lý được tin."
                    )
                scan_status.update(
                    label=(
                        f"Đã quét {scan_stats['scanned']} tin; "
                        f"xử lý thành công {scan_stats['success']} tin; "
                        f"đã lưu {scan_stats['images_saved']} ảnh..."
                    )
                )
                return succeeded or is_skipped

            def defer_unmatched_images(message):
                deferred_unmatched_messages.append(message)

            def save_unmatched_images(message):
                pending_id = save_pending_room_images(
                    message["group_name"],
                    message.get("raw_text", ""),
                    message.get("images", []),
                )
                if pending_id is not None:
                    scan_stats["pending_image_groups"] += 1
                    scan_stats["images_saved"] += sum(
                        1
                        for image in message.get("images", [])
                        if isinstance(image, dict) and image.get("path")
                    )
                    scan_status.update(
                        label=(
                            f"Đã quét {scan_stats['scanned']} tin; "
                            f"có {scan_stats['pending_image_groups']} nhóm ảnh "
                            "đang chờ bạn xác nhận phòng..."
                        )
                    )

            def update_scan_progress(group_name, current, total):
                scan_status.update(
                    label=(
                        f"Đang đọc ảnh/tin nhắn {current}/{total} "
                        f"trong nhóm {group_name}..."
                    )
                )

            def _flush_deferred_images():
                while deferred_image_messages:
                    message = deferred_image_messages.pop(0)
                    added = attach_images_to_room_for_message(
                        message["group_name"],
                        message["raw_text"],
                        message["images"],
                    )
                    if added is None:
                        deferred_unmatched_messages.append(message)
                    else:
                        scan_stats["images_saved"] += added
                while deferred_unmatched_messages:
                    message = deferred_unmatched_messages.pop(0)
                    save_unmatched_images(message)

            with st.spinner("Đang quét và lưu từng tin nhắn..."):
                try:
                    import importlib
                    import src.local_processor as _lp_mod
                    import src.zalo_pairing as _zp_mod
                    import src.zalo_images as _zi_mod
                    import src.zalo_collector as _zc_mod

                    importlib.reload(_lp_mod)
                    importlib.reload(_zp_mod)
                    importlib.reload(_zi_mod)
                    importlib.reload(_zc_mod)
                    ZaloCollector = _zc_mod.ZaloCollector
                    collector = ZaloCollector(headless=config.get("zalo_headless", False))
                    groups = config.get("zalo_target_groups", [])
                    msgs = collector.scan_group_messages(
                        groups,
                        max_messages_per_group=30,
                        on_message=process_scanned_message,
                        on_progress=update_scan_progress,
                        on_unmatched_images=defer_unmatched_images,
                        skip_existing=not force_rescan,
                        since_timestamp=None,
                    )
                    # Cập nhật mốc thời gian quét cho tất cả các nhóm không bị lỗi (kể cả khi chỉ có ảnh chờ xác nhận)
                    failed_groups = {
                        m.get("group_name")
                        for m in msgs
                        if m.get("processing_error") or m.get("retry_error")
                    }
                    for g in groups:
                        if g not in failed_groups:
                            set_last_scan_time(g, scan_started_at)
                    if not failed_groups:
                        group_times = [t for g in groups if (t := get_last_scan_time(g)) is not None]
                        set_last_scan_time(
                            "__global__",
                            min(group_times) if group_times else scan_started_at,
                        )

                    # L\u01b0u th\u1ed1ng k\u00ea l\u1ea7n qu\u00e9t
                    update_scan_session(
                        current_scan_session_id,
                        scanned_count=scan_stats.get("scanned", 0),
                        rooms_count=scan_stats.get("success", 0),
                    )

                    _flush_deferred_images()
                    for message in msgs:
                        for image_error in message.get("image_errors", []):
                            st.warning(
                                f"Ảnh trong nhóm {message['group_name']} vẫn lỗi "
                                f"sau khi quét lại: {image_error}"
                            )
                        final_error = message.get("processing_error") or message.get("retry_error")
                        if final_error:
                            st.error(
                                f"Tin trong nhóm {message['group_name']} vẫn lỗi "
                                f"sau khi quét lại: {final_error}"
                            )
                    
                    st.session_state["last_scan_messages"] = scan_stats.get("scanned", 0)
                    st.session_state["last_scan_rooms"] = scan_stats.get("success", 0)
                    st.session_state["_saved_studio_session_id"] = current_scan_session_id
                    st.session_state.pop("studio_session_filter", None)
                    st.session_state["_saved_tab3_session_id"] = current_scan_session_id
                    st.session_state.pop("tab3_session_filter", None)
                    metric_scanned.metric(
                        label="📥 Tin nhắn đã quét (1 lần quét)",
                        value=st.session_state["last_scan_messages"],
                    )
                    metric_rooms.metric(
                        label="🏡 Phòng bóc tách (1 lần quét)",
                        value=st.session_state["last_scan_rooms"],
                    )

                    if len(msgs) == 0:
                        scan_status.update(label="Hoàn thành: Không có tin nhắn mới.", state="complete")
                        if not force_rescan and last_scan_time:
                            st.info(
                                f"✅ Đã quét xong các nhóm! Không có tin nhắn mới nào phát sinh kể từ lần quét trước ({format_vietnam_datetime(last_scan_time.isoformat())})."
                            )
                        else:
                            st.warning("⚠️ Không tìm thấy tin nhắn mới nào. Vui lòng kiểm tra lại danh sách tên nhóm trong Tab 'Cài Đặt Hệ Thống' có khớp chính xác với tên nhóm Zalo bạn đã tham gia không nhé!")
                    else:
                        scan_status.update(
                            label=(
                                f"Hoàn thành: đã quét {scan_stats['scanned']} tin; "
                                f"xử lý thành công {scan_stats['success']} tin; "
                                f"đã lưu {scan_stats['images_saved']} ảnh; "
                                f"{scan_stats['pending_image_groups']} nhóm ảnh chờ xác nhận."
                            ),
                            state="complete"
                        )
                        st.success(
                            f"Hoàn thành! Đã quét {scan_stats['scanned']} tin; "
                            f"bóc tách thành công {scan_stats['success']} tin phòng trọ, "
                            f"đã lưu {scan_stats['images_saved']} ảnh phòng, "
                            f"{scan_stats['pending_image_groups']} nhóm ảnh chờ bạn ghép, "
                            f"bỏ qua/chưa xử lý {scan_stats['skipped']} tin."
                        )
                        time.sleep(2)
                        st.rerun()
                except Exception as e:
                    try:
                        _flush_deferred_images()
                    except Exception:
                        pass
                    scan_status.update(
                        label=f"Lỗi quét sau khi đã lưu {scan_stats['scanned']} tin.",
                        state="error",
                        expanded=True
                    )
                    st.error(f"Lỗi quét Zalo: {str(e)}")

    with c_right:
        st.subheader("📥 Thử Nghiệm Nhanh Bằng Dán Tin Nhắn")
        st.write("Dán nội dung tin nhắn để kiểm tra khả năng bóc tách dữ liệu phòng:")
        
        sample_placeholder = """CHO THUÊ PHÒNG TRỌ BAN CÔNG FULL NỘI THẤT Q10
Địa chỉ: 284 Tô Hiến Thành, P14, Q10
Giá: 4.5tr/tháng, cọc 1 tháng
Phòng rộng 28m2, có máy lạnh, tủ lạnh, giường nệm, kệ bếp, máy giặt chung, giờ giấc tự do không chung chủ, có thang máy.
Điện 3.8k/kwh, nước 100k/người, xe free 1 chiếc.
Liên hệ: 0909123456 xem phòng trực tiếp."""

        raw_input = st.text_area("Nội dung tin nhắn Zalo gốc:", value=sample_placeholder, height=180)
        group_input = st.text_input("Tên nhóm Zalo:", value="Nhóm Tìm Phòng Trọ Quận 10")
        
        auto_sheet_check = st.checkbox("Tự động đẩy vào Google Sheets", value=True)

        if st.button("🚀 Xử Lý & Sinh Dữ Liệu Ngay", type="primary"):
            if not raw_input.strip():
                st.warning("Vui lòng dán nội dung tin nhắn.")
            else:
                with st.spinner("Đang bóc tách dữ liệu và tạo nội dung bằng bộ xử lý cục bộ..."):
                    res = process_single_message(
                        raw_text=raw_input,
                        group_name=group_input,
                        sender="Thủ công",
                        auto_sync_sheets=auto_sheet_check,
                        auto_post=False
                    )
                    if res.get("success"):
                        st.success("🎉 Xử lý thành công! Phòng đã được lưu vào cơ sở dữ liệu.")
                        st.json(res["room_info"])
                    else:
                        st.warning(res.get("message", "Không thể xử lý tin nhắn."))

# ----------------- TAB 2: STUDIO DUYỆT & GOOGLE SHEETS -----------------
if tab2.open is not False:
  with tab2:
    st.subheader("✍️ Studio Biên Tập & Google Sheets Studio")
    st.write("Xem lại thông tin phòng chuẩn hóa, quản lý ảnh và đẩy dữ liệu lên Google Sheets Studio & Google Drive.")

    filter_choices = ["Tất cả", "Chờ duyệt / Bản nháp (draft)", "Đã đăng (posted)"]
    saved_filter = st.session_state.get("_saved_studio_filter_status", filter_choices[0])
    default_filter_idx = filter_choices.index(saved_filter) if saved_filter in filter_choices else 0

    col_filter, col_session = st.columns([3, 2])
    with col_filter:
        filter_status = st.radio(
            "Lọc danh sách:",
            filter_choices,
            index=default_filter_idx,
            horizontal=True,
            key="studio_status_radio",
        )
        st.session_state["_saved_studio_filter_status"] = filter_status
    with col_session:
        all_sessions = get_scan_sessions(limit=50)
        if all_sessions:
            session_options = [_fmt_session_label(s) for s in all_sessions] + ["Tất cả lần quét"]
            session_ids = [s["id"] for s in all_sessions] + [None]
        else:
            session_options = ["Tất cả lần quét"]
            session_ids = [None]
        default_session_idx = 0
        if "_saved_studio_session_id" in st.session_state:
            saved_sid = st.session_state["_saved_studio_session_id"]
            if saved_sid in session_ids:
                default_session_idx = session_ids.index(saved_sid)
        if (
            "studio_session_filter" in st.session_state
            and st.session_state["studio_session_filter"] not in range(len(session_options))
        ):
            st.session_state.pop("studio_session_filter", None)
        selected_session_idx = st.selectbox(
            "Lọc theo lần quét:",
            range(len(session_options)),
            format_func=lambda i: session_options[i],
            index=default_session_idx,
            key="studio_session_filter",
        )
        selected_session_id = session_ids[selected_session_idx]
        st.session_state["_saved_studio_session_id"] = selected_session_id

    status_param = None
    if filter_status == "Chờ duyệt / Bản nháp (draft)":
        status_param = "draft"
    elif filter_status == "Đã đăng (posted)":
        status_param = "posted"

    rooms = [
        r
        for r in get_rooms(limit=None, status=status_param, scan_session_id=selected_session_id)
        if not r.get("studio_sheets_synced")
    ]

    if not rooms:
        st.info("Hiện chưa có phòng nào chưa đẩy lên Google Sheets Studio trong danh sách. Hãy quét Zalo hoặc dán tin nhắn thử nghiệm ở Tab 1!")
    else:
        gallery_exp = st.expander(
            "🖼️ Ảnh phòng đã lưu",
            expanded=False,
            key="studio_saved_gallery_exp",
            on_change="rerun",
        )
        if gallery_exp.open is not False:
            with gallery_exp:
                saved_image_paths_by_room = {}
                for room in rooms:
                    imgs = room.get("images", [])
                    if not imgs:
                        continue
                    saved_paths = []
                    for image in imgs:
                        if not isinstance(image, dict):
                            continue
                        image_path = image.get("path", "")
                        image_url = image.get("url", "")
                        if src.zalo_collector.is_ignored_image_url(image_url):
                            continue
                        if image_path:
                            resolved_path = Path(__file__).resolve().parent / image_path
                            if resolved_path.is_file():
                                saved_paths.append(str(resolved_path))
                    if saved_paths:
                        saved_image_paths_by_room[room["id"]] = saved_paths

                if saved_image_paths_by_room:
                    room_by_id = {room["id"]: room for room in rooms}
                    photo_room_ids = list(saved_image_paths_by_room)
                    if st.session_state.get("studio_photo_room") not in photo_room_ids:
                        st.session_state.pop("studio_photo_room", None)
                    selected_room_id = st.selectbox(
                        "Chọn phòng để xem ảnh",
                        photo_room_ids,
                        format_func=lambda room_id: (
                            f"#{room_id} · "
                            f"{room_by_id[room_id].get('district') or 'Chưa rõ khu vực'} · "
                            f"{room_by_id[room_id].get('price') or 'Chưa rõ giá'}"
                        ),
                        key="studio_photo_room",
                    )
                    gallery_columns = st.columns(8)
                    for image_index, image_path in enumerate(
                        saved_image_paths_by_room[selected_room_id]
                    ):
                        with gallery_columns[image_index % len(gallery_columns)]:
                            st.image(image_path, width="stretch")
                else:
                    st.info("Các phòng hiển thị hiện chưa có ảnh hợp lệ được lưu.")
        st.markdown("---")

        pending_image_groups = src.database.get_pending_room_images()
        pending_exp = st.expander(
            f"📥 Ảnh Zalo chờ xác nhận ({len(pending_image_groups)})",
            expanded=False,
            key="studio_pending_images_exp",
            on_change="rerun",
        )
        manual_upload_exp = st.expander(
            "📤 Tải ảnh lên và gắn trực tiếp theo ID phòng",
            expanded=False,
            key="studio_manual_upload_exp",
            on_change="rerun",
        )

        room_labels = {}
        room_ids = []
        if pending_exp.open is not False or manual_upload_exp.open is not False:
            room_options = get_room_options_fast(limit=150)
            room_labels = {
                room["id"]: (
                    f"#{room['id']} · {room.get('district') or 'Chưa rõ khu vực'} · "
                    f"{room.get('price') or 'Chưa rõ giá'} · "
                    f"{room.get('title') or 'Chưa có tiêu đề'}"
                )
                for room in room_options
            }
            room_ids = list(room_labels)

        if pending_exp.open is not False:
            with pending_exp:
                if pending_image_groups:
                    if st.button("🗑️ Xóa toàn bộ ảnh chờ xác nhận", key="btn_dismiss_all_pending", width="stretch"):
                        dismiss_count = dismiss_all_pending_room_images()
                        st.success(f"Đã xóa toàn bộ {dismiss_count} nhóm ảnh chờ xác nhận!")
                        st.rerun()

                    pending_page_size = 15
                    total_pending_pages = max(1, (len(pending_image_groups) + pending_page_size - 1) // pending_page_size)
                    if total_pending_pages > 1:
                        pending_page = st.number_input(
                            f"Trang ảnh chờ xác nhận (1 - {total_pending_pages}, mỗi trang {pending_page_size} nhóm):",
                            min_value=1,
                            max_value=total_pending_pages,
                            value=1,
                            step=1,
                            key="pending_images_page",
                        )
                    else:
                        pending_page = 1
                    p_start = (int(pending_page) - 1) * pending_page_size
                    visible_pendings = pending_image_groups[p_start : p_start + pending_page_size]

                    for pending in visible_pendings:
                        with st.container(border=True):
                            st.markdown(
                                f"**Nhóm:** {pending['group_name']}  \n"
                                f"**Tin kèm ảnh:** "
                                f"{pending.get('raw_text') or 'Không có nội dung văn bản'}"
                            )
                            pending_images = []
                            for image in pending.get("images", []):
                                image_url = image.get("url", "")
                                image_path = image.get("path", "")
                                if (
                                    image_path
                                    and not src.zalo_collector.is_ignored_image_url(
                                        image_url
                                    )
                                ):
                                    resolved_path = (
                                        Path(__file__).resolve().parent / image_path
                                    )
                                    if resolved_path.is_file():
                                        pending_images.append(
                                            (image_path, str(resolved_path))
                                        )
                            if pending_images:
                                image_columns = st.columns(4)
                                for image_index, (image_path, resolved_path) in enumerate(
                                    pending_images
                                ):
                                    with image_columns[image_index % 4]:
                                        st.image(resolved_path, width="stretch")
                                        if st.button(
                                            "🗑 Xóa khỏi hàng chờ",
                                            key=(
                                                f"remove_pending_image_"
                                                f"{pending['id']}_{image_index}"
                                            ),
                                        ):
                                            try:
                                                remove_pending_room_image(
                                                    pending["id"], image_path
                                                )
                                            except ValueError as error:
                                                st.error(str(error))
                                            else:
                                                st.rerun()
                            else:
                                st.warning("Không tìm thấy tệp ảnh trên máy.")

                            if room_ids and pending_images:
                                target_room_id = st.selectbox(
                                    "Chọn đúng phòng trước khi gắn ảnh",
                                    room_ids,
                                    format_func=lambda room_id: room_labels[room_id],
                                    key=f"pending_image_room_{pending['id']}",
                                )
                                assign_col, dismiss_col = st.columns(2)
                                with assign_col:
                                    if st.button(
                                        "✅ Xác nhận gắn ảnh",
                                        key=f"assign_pending_image_{pending['id']}",
                                    ):
                                        try:
                                            added = assign_pending_room_images(
                                                pending["id"], target_room_id
                                            )
                                        except ValueError as error:
                                            st.error(str(error))
                                        else:
                                            if added:
                                                st.success(
                                                    f"Đã gắn {added} ảnh vào phòng "
                                                    f"#{target_room_id}."
                                                )
                                            else:
                                                st.info(
                                                    f"Ảnh đã có sẵn trong phòng "
                                                    f"#{target_room_id}."
                                                )
                                            st.rerun()
                                with dismiss_col:
                                    if st.button(
                                        "Bỏ qua ảnh này",
                                        key=f"dismiss_pending_image_{pending['id']}",
                                    ):
                                        dismiss_pending_room_images(pending["id"])
                                        st.rerun()
                            elif not room_ids:
                                st.info("Chưa có phòng để gắn ảnh.")
                else:
                    st.info("Hiện không có ảnh Zalo nào chờ xác nhận.")

        if manual_upload_exp.open is not False:
            with manual_upload_exp:
                manual_room_id = st.selectbox(
                    "Chọn phòng nhận ảnh",
                    room_ids,
                    format_func=lambda room_id: room_labels[room_id],
                    key="manual_room_photo_target",
                )
                uploaded_room_images = st.file_uploader(
                    "Chọn ảnh JPG, PNG hoặc WEBP",
                    type=["jpg", "jpeg", "png", "webp"],
                    accept_multiple_files=True,
                    key="manual_room_photo_files",
                )
                if st.button(
                    "💾 Lưu ảnh vào phòng đã chọn",
                    key="save_manual_room_photos",
                ):
                    try:
                        saved_count = save_uploaded_room_images(
                            manual_room_id,
                            [
                                (image.name, image.getvalue())
                                for image in uploaded_room_images
                            ],
                        )
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.success(
                            f"Đã lưu {saved_count} ảnh cho phòng #{manual_room_id}."
                        )
                        st.rerun()

        col_studio_caption, col_studio_bulk = st.columns([3, 1.5])
        with col_studio_caption:
            st.caption(
                f"📌 Đang hiển thị đầy đủ **{len(rooms)}** phòng của lần quét đã chọn. "
                "Bấm mở từng phòng để tải ảnh và biên tập bài đăng."
            )
        with col_studio_bulk:
            if st.button("📊 Đẩy tất cả lên Sheets Studio & Drive", key="btn_sync_studio_bulk", width="stretch"):
                rooms_to_sync = [r for r in rooms if not r.get("studio_sheets_synced")]
                if not rooms_to_sync:
                    st.info("Tất cả phòng hiển thị đã được đẩy lên Google Sheets Studio.")
                else:
                    studio_sheets = get_studio_sheets_service()
                    progress_bar = st.progress(0)
                    synced_count = 0
                    last_err = ""
                    total_sync = len(rooms_to_sync)
                    for idx, rm in enumerate(rooms_to_sync):
                        ok, msg, drive_link = studio_sheets.sync_studio_room(rm)
                        if ok:
                            update_room(rm["id"], {
                                "studio_sheets_synced": 1,
                                "studio_drive_link": drive_link,
                            })
                            delete_room_local_images(rm["id"])
                            synced_count += 1
                        else:
                            last_err = msg
                        progress_bar.progress((idx + 1) / total_sync)
                    if synced_count == total_sync:
                        st.success(f"Đã đẩy {synced_count}/{total_sync} phòng lên Google Sheets Studio & Drive!")
                        st.rerun()
                    elif synced_count > 0:
                        st.warning(f"Đã đẩy {synced_count}/{total_sync} phòng. Lỗi gần nhất: {last_err}")
                    else:
                        st.error(f"Đẩy thất bại: {last_err}")

        for r in rooms:
            room_exp = st.expander(
                f"🏡 [{r.get('district') or 'Khu vực'}] {r.get('title')} — 💰 {r.get('price')} (ID: #{r.get('id')})",
                expanded=False,
                key=f"studio_room_exp_{r['id']}",
                on_change="rerun",
            )
            if room_exp.open is False:
                continue
            with room_exp:
                # 1. Khu vực Quản lý & Hiển thị ảnh phòng (Trải rộng TO HẾT KHUNG 100%)
                room_images = [
                    img for img in r.get("images", [])
                    if isinstance(img, dict) and img.get("path")
                ]
                valid_saved_images = []
                for img in room_images:
                    rel_path = img.get("path", "")
                    resolved_path = Path(__file__).resolve().parent / rel_path
                    if resolved_path.is_file():
                        valid_saved_images.append((img, str(resolved_path), rel_path))

                img_header_col, img_add_col = st.columns([3, 1])
                with img_header_col:
                    st.markdown(f"#### 🖼️ Ảnh phòng ({len(valid_saved_images)} ảnh)")
                with img_add_col:
                    upload_pop = st.popover(
                        "➕ Thêm ảnh từ máy tính",
                        width="stretch",
                        key=f"pop_upload_room_{r['id']}",
                        on_change="rerun",
                    )
                    if upload_pop.open is not False:
                        with upload_pop:
                            new_uploads = st.file_uploader(
                                "Chọn ảnh JPG, PNG hoặc WEBP",
                                type=["jpg", "jpeg", "png", "webp"],
                                accept_multiple_files=True,
                                key=f"uploader_room_{r['id']}",
                            )
                            if st.button("💾 Lưu ảnh vào phòng", key=f"btn_save_upload_{r['id']}", width='stretch'):
                                if new_uploads:
                                    try:
                                        saved_count = save_uploaded_room_images(
                                            r["id"],
                                            [(up.name, up.getvalue()) for up in new_uploads],
                                        )
                                        st.success(f"Đã thêm {saved_count} ảnh!")
                                        st.rerun()
                                    except Exception as err:
                                        st.error(str(err))
                                else:
                                    st.warning("Vui lòng chọn ít nhất 1 ảnh.")

                if valid_saved_images:
                    with st.container(height=320, border=True):
                        cols = st.columns(4)
                        for idx, (img_dict, resolved_path, rel_path) in enumerate(valid_saved_images):
                            with cols[idx % 4]:
                                st.image(resolved_path, width='stretch')
                                btn_c1, btn_c2 = st.columns([1, 1])
                                with btn_c1:
                                    if st.button("🔍 Xem", key=f"view_img_{r['id']}_{idx}", width='stretch'):
                                        show_room_image_dialog(resolved_path, r.get("title", ""))
                                delightfully_key = f"del_img_{r['id']}_{idx}"
                                with btn_c2:
                                    if st.button("🗑️ Xóa", key=delightfully_key, width='stretch'):
                                        remove_room_image(r["id"], rel_path)
                                        st.rerun()
                else:
                    st.info("Chưa có ảnh nào được lưu cho phòng này. Bấm nút **'➕ Thêm ảnh từ máy tính'** ở trên để tải ảnh lên.")

                st.markdown("---")

                # 2. Khu vực 2 cột: Thông tin phòng | Google Sheets Studio & Drive
                col_info, col_studio = st.columns([1.2, 1])

                with col_info:
                    st.markdown("#### 📋 Thông Tin Chuẩn Hóa")
                    st.markdown(f"**Nhóm Zalo:** `{r.get('group_name') or 'Chưa rõ'}`")
                    st.markdown(f"**Vị trí:** {r.get('address')}, {r.get('district')}")
                    st.markdown(f"**Giá thuê:** `{r.get('price')}` | **Diện tích:** `{r.get('area') or 'Chưa rõ'}`")
                    st.markdown(f"**Tiện ích:** {', '.join(r.get('amenities', []))}")
                    listing_details = r.get("listing_details", {})
                    # Ẩn các trường chi tiết phí và dịch vụ phụ theo yêu cầu
                    hidden_keys = {
                        "commission_percent",    # Hoa hồng (%)
                        "lease_months",          # Hợp đồng (tháng)
                        "room_type",             # Loại phòng
                        "vacant_rooms",          # Phòng trống
                        "elevator",              # Thang máy
                        "electric_fee",          # Điện (đồng)
                        "water_fee",             # Nước (đồng)
                        "water_unit",            # Đơn vị nước
                        "internet_fee",          # Mạng (đồng)
                        "common_service_fee",    # Dịch vụ chung (đồng)
                        "common_service_unit",   # Đơn vị dịch vụ chung
                        "washing_machine_fee",   # Phí máy giặt (đồng)
                        "washing_machine_type",  # Máy giặt chung/riêng
                        "deposit_terms",         # Tiền cọc
                        "pets",                  # Thú cưng
                        "electric_vehicles",     # Xe điện
                        "foreign_guests",        # Khách nước ngoài
                    }
                    detail_rows = [
                        (label, listing_details.get(key))
                        for key, label in src.local_processor.LISTING_DETAIL_LABELS.items()
                        if key not in hidden_keys and listing_details.get(key) not in ("", None, [], 0, "0")
                    ]
                    if detail_rows or r.get("group_name"):
                        st.markdown("**Thông tin bóc tách mở rộng:**")
                        if r.get("group_name"):
                            st.caption(f"Nhóm Zalo: {r.get('group_name')}")
                        for label, value in detail_rows:
                            st.caption(f"{label}: {value}")

                with col_studio:
                    st.markdown("#### 📊 Google Sheets Studio & Drive")
                    st.markdown(f"**Google Sheets Studio:** {'✅ Đã đẩy' if r.get('studio_sheets_synced') else '❌ Chưa đẩy'}")
                    if r.get("studio_drive_link"):
                        st.markdown(f"**Ảnh Google Drive:** [Mở thư mục ảnh]({r['studio_drive_link']})")

                    # Nút đồng bộ Sheet Studio & Google Drive riêng cho phòng này
                    if st.button("📊 Đẩy vào Sheets Studio & Drive", key=f"sync_sheet_{r['id']}", type="primary"):
                        studio_sheets = get_studio_sheets_service()
                        with st.spinner("Đang tải ảnh lên Google Drive và đẩy dữ liệu lên Google Sheets Studio..."):
                            ok, msg, drive_link = studio_sheets.sync_studio_room(r)
                        if ok:
                            update_room(r['id'], {
                                "studio_sheets_synced": 1,
                                "studio_drive_link": drive_link,
                            })
                            deleted_count = delete_room_local_images(r['id'])
                            if deleted_count:
                                st.success(f"{msg} Đã xóa {deleted_count} ảnh trên máy tính.")
                            else:
                                st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)

# ----------------- TAB 3: DỮ LIỆU PHÒNG TRỌ -----------------
@st.cache_data(ttl=20)
def get_cached_table_data(limit: int = 100, scan_session_id: int = None) -> list:
    all_rooms = get_rooms(limit=limit, scan_session_id=scan_session_id)
    if not all_rooms:
        return []
    table_data = []
    for rm in all_rooms:
        listing_details = rm.get("listing_details", {})
        display_details = dict(listing_details)
        display_details["alley"] = src.local_processor.extract_alley(
            display_details.get("address_number", "")
        )
        display_details["address_detail"] = (
            src.local_processor.extract_address_detail(rm.get("address", ""))
        )
        display_details["vacant_rooms"] = (
            src.local_processor.extract_vacant_rooms(rm.get("original_text", ""))
        )
        row = {
            "ID": rm["id"],
            "Thời Gian": src.database.format_vietnam_datetime(
                rm.get("created_at", "")
            ),
            "Nhóm Zalo": rm.get("group_name", ""),
            src.local_processor.LISTING_DETAIL_LABELS["listing_code"]: listing_details.get(
                "listing_code", ""
            ),
            "Địa Chỉ": rm.get("address", ""),
            src.local_processor.LISTING_DETAIL_LABELS["alley"]: display_details.get(
                "alley", ""
            ),
            src.local_processor.LISTING_DETAIL_LABELS["address_detail"]: display_details.get(
                "address_detail", ""
            ),
            "Quận/Huyện": rm.get("district", ""),
            src.local_processor.LISTING_DETAIL_LABELS["room_type"]: display_details.get(
                "room_type", ""
            ),
            "Giá": rm.get("price", ""),
            "Diện Tích": rm.get("area", ""),
            src.local_processor.LISTING_DETAIL_LABELS["vacant_rooms"]: display_details.get(
                "vacant_rooms", ""
            ),
            src.local_processor.LISTING_DETAIL_LABELS["available_date"]: display_details.get(
                "available_date", ""
            ),
        }
        row.update({
            label: display_details.get(key, "")
            for key, label in src.local_processor.LISTING_DETAIL_LABELS.items()
            if key not in {
                "listing_code",
                "address_number",
                "alley",
                "address_detail",
                "fix_price",
                "room_type",
                "vacant_rooms",
                "available_date",
            }
        })
        district = rm.get("district")
        if district:
            price = rm.get("price") or "giá liên hệ"
            row["Tiêu Đề"] = f"Phòng trọ cho thuê tại {district} - {price}"
        else:
            row["Tiêu Đề"] = "Cho thuê phòng trọ"
        row["SĐT"] = rm.get("contact_phone", "")
        row["Đã Sheet"] = "✅" if rm.get("sheets_synced") else "❌"
        table_data.append(row)
    return table_data

if tab3.open is not False:
  with tab3:
    col_t3_title, col_t3_session, col_t3_btn, col_t3_sheet = st.columns([2.5, 2, 1, 1.3])
    with col_t3_title:
        st.subheader("📋 Bảng Dữ Liệu Phòng Trọ Đã Lưu Trữ")
    with col_t3_session:
        t3_sessions = get_scan_sessions(limit=50)
        if t3_sessions:
            t3_session_options = [_fmt_session_label(s) for s in t3_sessions] + ["Tất cả lần quét"]
            t3_session_ids = [s["id"] for s in t3_sessions] + [None]
        else:
            t3_session_options = ["Tất cả lần quét"]
            t3_session_ids = [None]
        default_t3_idx = 0
        if "_saved_tab3_session_id" in st.session_state:
            saved_t3_sid = st.session_state["_saved_tab3_session_id"]
            if saved_t3_sid in t3_session_ids:
                default_t3_idx = t3_session_ids.index(saved_t3_sid)
        if (
            "tab3_session_filter" in st.session_state
            and st.session_state["tab3_session_filter"] not in range(len(t3_session_options))
        ):
            st.session_state.pop("tab3_session_filter", None)
        t3_selected_session_idx = st.selectbox(
            "Lọc theo lần quét:",
            range(len(t3_session_options)),
            format_func=lambda i: t3_session_options[i],
            index=default_t3_idx,
            key="tab3_session_filter",
        )
        t3_selected_session_id = t3_session_ids[t3_selected_session_idx]
        st.session_state["_saved_tab3_session_id"] = t3_selected_session_id
    with col_t3_btn:
        if st.button("🔄 Làm mới dữ liệu", key="btn_refresh_tab3"):
            get_cached_table_data.clear()
            st.rerun()
    with col_t3_sheet:
        if st.button("📊 Đẩy lên Google Sheets", key="btn_sync_sheets_tab3"):
            rooms_to_sync = [
                r for r in get_rooms(limit=100000, scan_session_id=t3_selected_session_id)
                if not r.get("sheets_synced")
            ]
            if not rooms_to_sync:
                st.info("Tất cả phòng trong danh sách đã được đẩy lên Google Sheets.")
            else:
                _, _, sheets_service, _ = get_services()
                progress_bar = st.progress(0)
                synced_count = 0
                last_err = ""
                total_sync = len(rooms_to_sync)
                for idx, r in enumerate(rooms_to_sync):
                    ok, msg = sheets_service.sync_room(r)
                    if ok:
                        update_room(r["id"], {"sheets_synced": 1})
                        synced_count += 1
                    else:
                        last_err = msg
                    progress_bar.progress((idx + 1) / total_sync)
                get_cached_table_data.clear()
                if synced_count == total_sync:
                    st.success(f"Đã đẩy {synced_count}/{total_sync} phòng lên Google Sheets!")
                elif synced_count > 0:
                    st.warning(f"Đã đẩy {synced_count}/{total_sync} phòng. Lỗi gần nhất: {last_err}")
                else:
                    st.error(f"Đẩy thất bại: {last_err}")
        if st.button("🗑️ Xóa bảng phòng", key="btn_clear_rooms_tab3"):
            deleted_count = delete_all_rooms()
            get_cached_table_data.clear()
            st.success(f"Đã xóa {deleted_count} phòng khỏi bảng dữ liệu.")
            st.rerun()

    table_data = get_cached_table_data(limit=100000, scan_session_id=t3_selected_session_id)
    if table_data:

        # Render as HTML to avoid Streamlit's Arrow dependency for dataframes.
        total_rows = len(table_data)
        page_size_options = ["Tất cả", 200, 500]
        default_page_size_idx = 0 if total_rows <= 500 else 1
        col_pg_info, col_pg_size, col_pg_num = st.columns([3, 1.2, 1.2])
        with col_pg_size:
            selected_page_size = st.selectbox(
                "Số dòng / trang:",
                page_size_options,
                index=default_page_size_idx,
                key=f"tab3_page_size_{t3_selected_session_id}",
            )
        if selected_page_size == "Tất cả":
            display_rows = table_data
            with col_pg_info:
                st.caption(f"Đang hiển thị đầy đủ **{total_rows} / {total_rows}** phòng.")
        else:
            pg_size = int(selected_page_size)
            total_pages = max(1, (total_rows + pg_size - 1) // pg_size)
            with col_pg_num:
                cur_page = int(
                    st.number_input(
                        f"Trang (1 - {total_pages}):",
                        min_value=1,
                        max_value=total_pages,
                        value=1,
                        step=1,
                        key=f"tab3_page_num_{t3_selected_session_id}_{pg_size}",
                    )
                )
            start_idx = (cur_page - 1) * pg_size
            end_idx = min(total_rows, start_idx + pg_size)
            display_rows = table_data[start_idx:end_idx]
            with col_pg_info:
                st.caption(
                    f"Đang hiển thị phòng thứ **{start_idx + 1}–{end_idx}** / **{total_rows}** phòng "
                    f"(Trang {cur_page}/{total_pages})."
                )
        headers = list(display_rows[0].keys())
        header_html = "".join(
            f"<th style='text-align:left;padding:10px;background:#f1f5f9;color:#0f172a;font-weight:700;font-size:13px;border-bottom:2px solid #cbd5e1;white-space:nowrap;{'min-width:360px;' if header == 'Gần' else ''}'>"
            f"{html.escape(header)}</th>"
            for header in headers
        )
        readonly_cols = {"ID", "Thời Gian", "Nhóm Zalo", "Đã Sheet"}
        rows_html = "".join(
            f"<tr style='background:{'#ffffff' if idx % 2 == 0 else '#f8fafc'};'>"
            + "".join(
                f"<td data-room-id='{html.escape(str(row['ID']))}' data-col='{html.escape(header)}' "
                f"data-editable='{'false' if header in readonly_cols else 'true'}' "
                f"data-orig='{html.escape(str(row[header]))}' "
                f"style='padding:8px 10px;border-top:1px solid #e2e8f0;color:#1e293b;font-size:13px;{'min-width:360px;' if header == 'Gần' else ''}'>"
                f"{html.escape(str(row[header]))}</td>"
                for header in headers
            )
            + "</tr>"
            for idx, row in enumerate(display_rows)
        )
        st.caption(
            "💡 **Hướng dẫn sửa nhanh:** Nhấn phím **`x`** để mở khóa các ô trên bảng • "
            "Nhấn phím **`Esc`** (khi đang gõ trong ô) rồi nhấn **`s`** để lưu và khóa lại."
        )
        st.markdown(
            "<div style='overflow-x:auto;border:1px solid #e2e8f0;border-radius:8px;'>"
            "<table id='tab3-rooms-table' style='width:100%;border-collapse:collapse;font-family:sans-serif;'>"
            f"<thead><tr>{header_html}</tr></thead>"
            f"<tbody>{rows_html}</tbody>"
            "</table></div>",
            unsafe_allow_html=True,
        )
        with st.container():
            st.markdown(
                "<style>div[data-testid='stTextArea']:has(textarea[aria-label='__tab3_edits_payload__']),"
                "div[data-testid='stButton']:has(button[kind='secondary'][data-testid*='tab3_inline_save_btn'])"
                "{position:fixed !important;left:-9999px !important;top:-9999px !important;width:1px !important;height:1px !important;overflow:hidden !important;opacity:0 !important;pointer-events:none !important;}</style>",
                unsafe_allow_html=True,
            )
            edits_payload = st.text_area("__tab3_edits_payload__", key="tab3_inline_edits_json", label_visibility="collapsed")
            if st.button("__tab3_save__", key="tab3_inline_save_btn"):
                if edits_payload and edits_payload.strip():
                    try:
                        changes = json.loads(edits_payload)
                        col_to_db = {
                            "Địa Chỉ": "address",
                            "Quận/Huyện": "district",
                            "Giá": "price",
                            "Diện Tích": "area",
                            "SĐT": "contact_phone",
                        }
                        label_to_detail_key = {
                            v: k for k, v in src.local_processor.LISTING_DETAIL_LABELS.items()
                        }
                        for rid_str, col_map in changes.items():
                            rid = int(rid_str)
                            rm = src.database.get_room_by_id(rid)
                            if not rm:
                                continue
                            updates = {}
                            details = dict(rm.get("listing_details") or {})
                            details_changed = False
                            for col_name, new_val in col_map.items():
                                if col_name in col_to_db:
                                    updates[col_to_db[col_name]] = new_val
                                elif col_name in label_to_detail_key:
                                    details[label_to_detail_key[col_name]] = new_val
                                    details_changed = True
                            if details_changed:
                                updates["listing_details"] = details
                            if updates:
                                src.database.update_room(rid, updates)
                        st.cache_data.clear()
                        st.toast("✅ Đã lưu thay đổi và khóa bảng!", icon="🔒")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Lỗi lưu bảng: {exc}")

        st.components.v1.html(
            """
            <script>
            (function() {
                const doc = window.parent.document;
                if (doc._tab3EditKeyBound) return;
                doc._tab3EditKeyBound = true;
                doc._tab3EditMode = false;

                function showBadge(text, bg) {
                    let badge = doc.getElementById('tab3-edit-badge');
                    if (!badge) {
                        badge = doc.createElement('div');
                        badge.id = 'tab3-edit-badge';
                        badge.style.cssText = 'position:fixed;bottom:16px;right:16px;z-index:99999;padding:8px 14px;border-radius:8px;font-size:13px;font-weight:600;color:#fff;box-shadow:0 4px 12px rgba(0,0,0,0.15);';
                        doc.body.appendChild(badge);
                    }
                    badge.textContent = text;
                    badge.style.background = bg;
                    badge.style.display = 'block';
                }

                function setEditMode(enabled) {
                    doc._tab3EditMode = enabled;
                    const table = doc.getElementById('tab3-rooms-table');
                    if (!table) return;
                    const cells = table.querySelectorAll('td[data-editable="true"]');
                    cells.forEach(td => {
                        td.contentEditable = enabled ? 'true' : 'false';
                        td.style.outline = enabled ? '1px dashed #94a3b8' : '';
                        td.style.backgroundColor = enabled ? '#fefce8' : '';
                    });
                    if (enabled) {
                        showBadge('🔓 Đang sửa bảng (nhấn Esc rồi S để lưu & khóa)', '#2563eb');
                    } else {
                        showBadge('🔒 Đã khóa bảng', '#16a34a');
                        setTimeout(() => {
                            const b = doc.getElementById('tab3-edit-badge');
                            if (b && !doc._tab3EditMode) b.style.display = 'none';
                        }, 2000);
                    }
                }

                doc.addEventListener('click', function(e) {
                    const td = e.target && e.target.closest ? e.target.closest('#tab3-rooms-table tbody td') : null;
                    if (!td) return;
                    const tr = td.parentElement;
                    if (!tr) return;
                    if (doc._tab3SelectedRow && doc._tab3SelectedRow !== tr) {
                        const origBg = doc._tab3SelectedRow.getAttribute('data-orig-bg') || '';
                        doc._tab3SelectedRow.style.backgroundColor = origBg;
                    }
                    if (!tr.hasAttribute('data-orig-bg')) {
                        tr.setAttribute('data-orig-bg', tr.style.backgroundColor || '');
                    }
                    tr.style.backgroundColor = '#dcfce7';
                    doc._tab3SelectedRow = tr;
                });

                doc.addEventListener('keydown', function(e) {
                    const active = doc.activeElement;
                    const inInput = active && (
                        active.tagName === 'INPUT' ||
                        active.tagName === 'TEXTAREA' ||
                        active.isContentEditable
                    );
                    if (e.key === 'Escape' && active && active.isContentEditable) {
                        active.blur();
                        return;
                    }
                    if (inInput) return;
                    const key = (e.key || '').toLowerCase();
                    if (key === 'x' && !doc._tab3EditMode) {
                        e.preventDefault();
                        setEditMode(true);
                    } else if (key === 's' && doc._tab3EditMode) {
                        e.preventDefault();
                        const table = doc.getElementById('tab3-rooms-table');
                        const changes = {};
                        if (table) {
                            table.querySelectorAll('td[data-editable="true"]').forEach(td => {
                                const orig = td.getAttribute('data-orig') || '';
                                const cur = td.innerText.trim();
                                if (cur !== orig) {
                                    const rid = td.getAttribute('data-room-id');
                                    const col = td.getAttribute('data-col');
                                    if (!changes[rid]) changes[rid] = {};
                                    changes[rid][col] = cur;
                                    td.setAttribute('data-orig', cur);
                                }
                            });
                        }
                        setEditMode(false);
                        if (Object.keys(changes).length > 0) {
                            const ta = doc.querySelector('textarea[aria-label="__tab3_edits_payload__"]');
                            if (ta) {
                                ta.focus();
                                const setter = Object.getOwnPropertyDescriptor(window.parent.HTMLTextAreaElement.prototype, 'value').set;
                                setter.call(ta, JSON.stringify(changes));
                                ta.dispatchEvent(new Event('input', { bubbles: true }));
                                ta.dispatchEvent(new Event('change', { bubbles: true }));
                                ta.blur();
                                setTimeout(() => {
                                    const btns = Array.from(doc.querySelectorAll('button'));
                                    const saveBtn = btns.find(b => b.innerText.includes('__tab3_save__'));
                                    if (saveBtn) saveBtn.click();
                                }, 250);
                            }
                        }
                    }
                });
            })();
            </script>
            """,
            height=0,
        )
        
        # Tải về file CSV dùng thư viện csv chuẩn tích hợp sẵn của Python
        output = io.StringIO()
        if table_data:
            writer = csv.DictWriter(output, fieldnames=list(table_data[0].keys()))
            writer.writeheader()
            writer.writerows(table_data)
        csv_bytes = output.getvalue().encode('utf-8-sig')

        st.download_button(
            label="📥 Tải Dữ Liệu Dạng CSV (Excel)",
            data=csv_bytes,
            file_name="danh_sach_phong_tro.csv",
            mime="text/csv"
        )
    else:
        st.info("Chưa có bản ghi nào trong cơ sở dữ liệu.")

# ----------------- TAB 4: CÀI ĐẶT HỆ THỐNG -----------------
if tab4.open is not False:
  with tab4:
    st.subheader("⚙️ Cấu Hình API & Tùy Chọn Hệ Thống")
    
    with st.form("settings_form"):
        st.markdown("### 1. 🧩 Bóc Tách Cục Bộ")
        st.caption("Bóc tách tin và tạo caption trên máy bằng quy tắc, không cần API hay kết nối Gemini.")

        st.markdown("### 2. 📊 Cấu Hình Google Sheets & Google Drive")
        st.markdown("#### 📋 Google Sheets - Dữ Liệu Phòng Trọ (Tab 3)")
        st.caption("Cách đơn giản nhất là dùng Apps Script Webhook (chỉ mất 1 phút thiết lập, không cần Google Cloud Console).")
        f_sheets_webhook = st.text_input("Google Apps Script Webhook URL (Dữ Liệu Phòng Trọ):", value=config.get("google_sheets_webhook_url", ""), placeholder="https://script.google.com/macros/s/.../exec")
        f_sheets_token = st.text_input("Mã bí mật Webhook (Dữ Liệu Phòng Trọ):", value=config.get("google_sheets_webhook_token", ""), type="password", help="Dùng cùng một chuỗi ngẫu nhiên dài trong Apps Script và ô này.")
        
        with st.expander("👉 Bấm vào đây để xem mã Apps Script mẫu cho Dữ Liệu Phòng Trọ (Copy & Dán)"):
            st.code(APPS_SCRIPT_SAMPLE, language="javascript")
            st.info("""
            **Cách lấy Webhook URL trong 3 bước:**
            1. Mở bảng tính Google Sheets của bạn.
            2. Chọn menu **Tiện ích mở rộng** (Extensions) ➔ **Apps Script**. Trong mã mẫu, thay `REPLACE_WITH_A_LONG_RANDOM_TOKEN` bằng một chuỗi ngẫu nhiên dài; nhập cùng chuỗi vào ô **Mã bí mật Webhook**.
            3. Nhấn **Triển khai** (Deploy) ➔ **Tùy chọn triển khai mới** (New deployment) ➔ Chọn loại **Ứng dụng web** (Web app). Chọn quyền gọi phù hợp; nếu chọn **Bất kỳ ai** (Anyone), endpoint có thể được gọi công khai nhưng yêu cầu token. Sao chép URL và dán vào ô bên trên. Mỗi lần sửa Apps Script, hãy tạo phiên bản triển khai mới.
            """)

        st.markdown("#### ✍️ Google Sheets & Google Drive - Studio Biên Tập & Duyệt Bài Đăng (Tab 2)")
        st.caption("Bảng tính riêng cho Studio (23 cột: ID, Thời Gian, Ngõ, Địa chỉ chữ, Quận/Huyện, Loại phòng, Giá, Diện Tích, Thang máy, Điện (đồng), Nước (đồng), Đơn vị nước, Mạng (đồng), Dịch vụ chung (đồng), Đơn vị dịch vụ chung, Tiền cọc, Số người tối đa, Thú cưng, Xe điện, Gần, Khách nước ngoài, [cột 22 trống], Link Ảnh Drive) và tự động tải ảnh lên Google Drive.")
        f_studio_sheets_webhook = st.text_input("Studio Apps Script Webhook URL:", value=config.get("studio_google_sheets_webhook_url", ""), placeholder="https://script.google.com/macros/s/.../exec")
        f_studio_sheets_token = st.text_input("Mã bí mật Webhook Studio:", value=config.get("studio_google_sheets_webhook_token", ""), type="password", help="Dùng cùng một chuỗi ngẫu nhiên dài trong Apps Script của Studio và ô này.")
        f_studio_drive_folder_id = st.text_input("ID Thư mục Google Drive gốc (Tùy chọn):", value=config.get("studio_google_drive_folder_id", ""), placeholder="VD: 1AbCdeFgHiJkLmNoPqRsTuVwXyZ (để trống sẽ tự tạo thư mục AnhPhongTro_Studio)")

        with st.expander("👉 Bấm vào đây để xem mã Apps Script mẫu cho Studio + Google Drive (Copy & Dán)"):
            st.code(STUDIO_APPS_SCRIPT_SAMPLE, language="javascript")
            st.info("""
            **Cách thiết lập Google Sheets Studio + Google Drive:**
            1. Tạo một bảng tính Google Sheets **mới** dành riêng cho Studio.
            2. Chọn **Tiện ích mở rộng** (Extensions) ➔ **Apps Script**, dán đoạn mã trên và thay `REPLACE_WITH_A_LONG_RANDOM_TOKEN` bằng chuỗi bí mật trùng với ô **Mã bí mật Webhook Studio**.
            3. Nhấn **Triển khai** (Deploy) ➔ **Tùy chọn triển khai mới** (New deployment) ➔ **Ứng dụng web** (Web app), cấp quyền truy cập Google Sheets & Google Drive khi được hỏi, chọn **Bất kỳ ai** (Anyone), rồi dán URL vào ô **Studio Apps Script Webhook URL**.
            """)

        st.markdown("### 3. 👥 Cấu Hình Nhóm Zalo")
        f_phone_override = st.text_input("SĐT Liên Hệ Thay Thế (Tùy chọn):", value=config.get("contact_phone_override", ""), placeholder="VD: 0988888888 (Nếu muốn thay SĐT người đăng gốc bằng SĐT của bạn)")
        
        groups_text = "\n".join(config.get("zalo_target_groups", []))
        f_groups = st.text_area("Danh sách tên các nhóm Zalo cần quét (Mỗi dòng một nhóm):", value=groups_text, height=120)
        
        f_headless = st.checkbox("Chạy ngầm trình duyệt Zalo (Headless)", value=config.get("zalo_headless", False))

        submitted = st.form_submit_button("💾 Lưu Cài Đặt", type="primary")
        if submitted:
            new_groups = [g.strip() for g in f_groups.split("\n") if g.strip()]
            updated_config = {
                **config,
                "google_sheets_webhook_url": f_sheets_webhook.strip(),
                "google_sheets_webhook_token": f_sheets_token.strip(),
                "studio_google_sheets_webhook_url": f_studio_sheets_webhook.strip(),
                "studio_google_sheets_webhook_token": f_studio_sheets_token.strip(),
                "studio_google_drive_folder_id": _normalize_drive_folder_id(f_studio_drive_folder_id),
                "contact_phone_override": f_phone_override.strip(),
                "zalo_target_groups": new_groups,
                "auto_publish": False,
                "zalo_headless": f_headless
            }
            if save_config(updated_config):
                st.success("✅ Đã lưu cấu hình thành công!")
                time.sleep(1)
                st.rerun()
            else:
                st.error("❌ Không thể lưu cấu hình.")
