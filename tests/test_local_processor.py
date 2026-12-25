from datetime import datetime, timezone, timedelta
import unittest

from src.local_processor import (
    LocalProcessor,
    has_area_value,
    is_ignorable_message,
    is_out_of_stock_message,
    omit_area_lines,
    is_sender_metadata_message,
    parse_zalo_message_time,
    sync_contact_lines,
)


class LocalProcessorTests(unittest.TestCase):
    def setUp(self):
        self.processor = LocalProcessor()

    def test_identifies_timestamp_reactions_and_recalled_messages_as_ignorable(self):
        self.assertTrue(
            is_ignorable_message("00:46 /-strong /-heart :> :o :-(( :-h")
        )
        self.assertTrue(is_ignorable_message("Tin nhắn đã được thu hồi"))
        self.assertTrue(is_ignorable_message("Đã thu hồi Đã thu hồi"))
        self.assertFalse(is_ignorable_message("Cho thuê phòng tại Cầu Giấy"))

    def test_ignores_zalo_group_invite_links(self):
        self.assertTrue(
            is_ignorable_message(
                "AE vào lấy nguồn đăng bài nhé: https://zalo.me/g/lylxuui8cz00ixcegxhc"
            )
        )
        self.assertTrue(
            is_ignorable_message(
                "Tham gia nhóm zalo.me/g/abc123xyz để nhận phòng"
            )
        )
        self.assertTrue(
            is_ignorable_message(
                "Link cộng đồng: chat.zalo.me/community/group456"
            )
        )

    def test_ignores_reaction_only_messages_with_sender_metadata(self):
        self.assertTrue(
            is_ignorable_message(
                "a\nNguyễn Thị Huyền\n00:46\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h"
            )
        )
        self.assertTrue(
            is_ignorable_message(
                "a\nDương Ngọc Ánhh\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h"
            )
        )
        self.assertFalse(
            is_ignorable_message(
                "a\nNguyễn Thị Huyền\n00:46\nCho thuê phòng tại Thanh Xuân\n/-heart"
            )
        )

    def test_detects_sender_metadata_on_image_only_messages(self):
        self.assertTrue(is_sender_metadata_message("a\nNguyễn Thị Huệ\n16:55"))
        self.assertTrue(is_sender_metadata_message("a\nDương Ngọc Ánhh"))
        self.assertTrue(is_sender_metadata_message("Nguyễn Thị Huệ 16:55"))
        self.assertTrue(is_sender_metadata_message("Nguyễn Thị Huệ"))

    def test_parse_zalo_message_time(self):
        from src.database import VIETNAM_TIMEZONE
        ref_dt = datetime(2026, 11, 17, 10, 30, tzinfo=VIETNAM_TIMEZONE)

        # 1. Giờ đứng độc lập hoặc trong metadata
        dt1 = parse_zalo_message_time("a\nNguyễn Văn A\n10:15\nCho thuê phòng...", reference_dt=ref_dt)
        self.assertIsNotNone(dt1)
        self.assertEqual(dt1.hour, 10)
        self.assertEqual(dt1.minute, 15)
        self.assertEqual(dt1.day, 17)

        # 2. Hôm qua HH:mm
        dt2 = parse_zalo_message_time("Hôm qua 23:14\nPhòng trọ...", reference_dt=ref_dt)
        self.assertIsNotNone(dt2)
        self.assertEqual(dt2.hour, 23)
        self.assertEqual(dt2.minute, 14)
        self.assertEqual(dt2.day, 16)

        # 3. Hôm nay HH:mm
        dt3 = parse_zalo_message_time("Hôm nay 08:05\nPhòng trọ...", reference_dt=ref_dt)
        self.assertIsNotNone(dt3)
        self.assertEqual(dt3.hour, 8)
        self.assertEqual(dt3.minute, 5)
        self.assertEqual(dt3.day, 17)

        # 4. Ngày đầy đủ: 15/11/2026 14:20
        dt4 = parse_zalo_message_time("15/11/2026 14:20\nLan Gấu\nNội dung", reference_dt=ref_dt)
        self.assertIsNotNone(dt4)
        self.assertEqual(dt4.year, 2026)
        self.assertEqual(dt4.month, 11)
        self.assertEqual(dt4.day, 15)
        self.assertEqual(dt4.hour, 14)
        self.assertEqual(dt4.minute, 20)

        # 5. Tin nhắn trống hoặc không có giờ
        self.assertIsNone(parse_zalo_message_time(""))
        self.assertIsNone(parse_zalo_message_time("Phòng trọ giá 3 triệu/tháng diện tích 30m2"))
        self.assertFalse(
            is_sender_metadata_message("a\nMã ST807\nĐịa chỉ: Ngõ 30 Phú Mỹ")
        )

    def test_extracts_room_fields_from_typical_zalo_listing(self):
        raw_text = """CHO THUÊ PHÒNG TRỌ BAN CÔNG FULL NỘI THẤT Q10
Địa chỉ: 284 Tô Hiến Thành, P14, Q10
Giá: 4.5tr/tháng, cọc 1 tháng
Phòng rộng 28m2, có máy lạnh, tủ lạnh, giường nệm, kệ bếp, máy giặt chung, giờ giấc tự do không chung chủ, có thang máy.
Điện 3.8k/kwh, nước 100k/người, xe free 1 chiếc.
Liên hệ: 0909123456 xem phòng trực tiếp."""

        result = self.processor.extract_room_info(raw_text)

        self.assertTrue(result["is_rental_listing"])
        self.assertEqual(result["title"], "CHO THUÊ PHÒNG TRỌ BAN CÔNG FULL NỘI THẤT Q10")
        self.assertEqual(result["price"], "4.5 triệu/tháng")
        self.assertEqual(result["area"], "28m2")
        self.assertEqual(result["address"], "284 Tô Hiến Thành, P14, Q10")
        self.assertEqual(result["district"], "Quận 10")
        self.assertEqual(result["contact_phone"], "0909123456")
        self.assertEqual(result["deposit"], "1 tháng")
        self.assertIn("Máy giặt chung", result["amenities"])
        self.assertIn("Điện 3.8k/kwh", result["extra_fees"])

    def test_parses_shorthand_price_without_mistaking_utility_fees(self):
        result = self.processor.extract_room_info(
            "Cho thuê phòng ở Bình Thạnh\n"
            "Điện 4k/kWh, nước 100k/người\n"
            "Giá 3tr5, diện tích 20 m²"
        )

        self.assertEqual(result["price"], "3.5 triệu/tháng")
        self.assertEqual(result["area"], "20m2")
        self.assertEqual(result["district"], "Bình Thạnh")

    def test_normalizes_grouped_price_and_country_code_phone(self):
        result = self.processor.extract_room_info(
            "Cho thuê phòng, giá 4.500.000đ/tháng\n"
            "Liên hệ +84 909 123 456"
        )

        self.assertEqual(result["price"], "4.5 triệu/tháng")
        self.assertEqual(result["contact_phone"], "0909123456")

    def test_generates_local_captions_without_external_service(self):
        fb_caption, threads_caption = self.processor.generate_social_posts({
            "title": "Phòng gần trung tâm",
            "price": "4 triệu/tháng",
            "area": "25m2",
            "district": "Quận 10",
            "city": "TP. Hồ Chí Minh",
            "amenities": ["Ban công", "Máy lạnh"],
            "contact_phone": "0909123456",
        })

        self.assertIn("4 triệu/tháng", fb_caption)
        self.assertIn("0909123456", threads_caption)
        self.assertLessEqual(len(threads_caption), 450)

    def test_omits_area_from_captions_when_area_is_missing(self):
        for area in ("", "Chưa rõ"):
            fb_caption, threads_caption = self.processor.generate_social_posts({
                "title": "Thuê tại Thanh Xuân",
                "price": "2.7 triệu/tháng",
                "area": area,
            })

            self.assertNotIn("📐", fb_caption)
            self.assertNotIn("📐", threads_caption)
            self.assertNotIn("Chưa cập nhật", fb_caption)
            self.assertIn("💰 Giá thuê: 2.700.000đ/tháng", fb_caption)
            self.assertIn("💰 2.700.000đ/tháng", threads_caption)

    def test_removes_stale_area_lines_from_existing_captions(self):
        fb_caption, threads_caption = omit_area_lines(
            "🏠 Tiêu đề\n📐 Diện tích: Chưa cập nhật\n💰 Giá thuê: 2.700.000đ/tháng",
            "🏠 Tiêu đề\n📐 Chưa cập nhật | 💰 2.700.000đ/tháng",
        )

        self.assertNotIn("📐", fb_caption)
        self.assertNotIn("📐", threads_caption)
        self.assertIn("💰 Giá thuê: 2.700.000đ/tháng", fb_caption)
        self.assertIn("💰 2.700.000đ/tháng", threads_caption)
        self.assertFalse(has_area_value("Chưa rõ"))

    def test_syncs_existing_caption_contact_lines_from_phone_column(self):
        fb_caption, threads_caption = sync_contact_lines(
            "🏠 Tiêu đề\n📞 Liên hệ: thông tin cũ",
            "🏠 Tiêu đề\n📩 thông tin cũ",
            "0906395524",
        )

        self.assertIn("📞 Liên hệ: 0906395524", fb_caption)
        self.assertIn("📩 0906395524", threads_caption)
        self.assertNotIn("thông tin cũ", fb_caption + threads_caption)

    def test_generates_caption_in_requested_listing_style(self):
        room_info = self.processor.extract_room_info(
            "PHÒNG TRỌ CẦU GIẤY: 30m² FULL NỘI THẤT, CHỈ 3,7 TRIỆU/THÁNG\n"
            "Địa chỉ: Cầu Giấy, Hà Nội\n"
            "Giá thuê: 3,7 triệu/tháng\n"
            "Diện tích: 30m²\n"
            "Máy lạnh, tủ lạnh, máy giặt, kệ bếp\n"
            "Điện: 4.000đ/số, Nước: 120.000đ/người, "
            "Dịch vụ chung: 140.000đ/người\n"
            "Nhận xe điện\n"
            "Nhận khách nước ngoài"
        )

        fb_caption, threads_caption = self.processor.generate_social_posts(room_info)

        self.assertIn("🏠 PHÒNG TRỌ CẦU GIẤY", fb_caption)
        self.assertIn("📍 Địa chỉ: Cầu Giấy, Hà Nội", fb_caption)
        self.assertIn("💰 Giá thuê: 3.700.000đ/tháng", fb_caption)
        self.assertIn("✨ Trang bị sẵn: Full nội thất", fb_caption)
        self.assertNotIn("✨ Trang bị sẵn: Máy lạnh", fb_caption)
        self.assertIn("✨ Full nội thất", threads_caption)
        self.assertNotIn("✨ Máy lạnh", threads_caption)
        self.assertNotIn("💡 Chi phí:", fb_caption)
        self.assertIn("🛵 Nhận xe điện", fb_caption)
        self.assertIn("🌏 Nhận khách nước ngoài", fb_caption)
        self.assertIn("3.700.000đ/tháng", threads_caption)
        self.assertLessEqual(len(threads_caption), 450)

    def test_facebook_caption_uses_alley_address_detail_and_full_furnishing(self):
        fb_caption, _ = self.processor.generate_social_posts({
            "title": "Thuê tại Thanh Xuân",
            "price": "2.7 triệu/tháng",
            "address": "số 12 ngõ 164 Vương Thừa Vũ, Thanh Xuân, Hà Nội",
            "district": "Thanh Xuân",
            "city": "Hà Nội",
            "amenities": ["Máy lạnh", "Nội thất"],
            "listing_details": {
                "alley": "164",
                "address_detail": "Vương Thừa Vũ, Thanh Xuân, Hà Nội",
            },
            "extra_fees": "Nước: 100k/người",
        })

        self.assertIn(
            "📍 Địa chỉ: Ngõ 164, Vương Thừa Vũ, Thanh Xuân, Hà Nội",
            fb_caption,
        )
        self.assertIn("✨ Trang bị sẵn: Full nội thất", fb_caption)
        self.assertNotIn("Máy lạnh", fb_caption)
        self.assertNotIn("💡 Chi phí:", fb_caption)

    def test_caption_does_not_invent_optional_rental_conditions(self):
        room_info = self.processor.extract_room_info(
            "Cho thuê phòng ở Bình Thạnh\nGiá 3 triệu"
        )

        fb_caption, _ = self.processor.generate_social_posts(room_info)

        self.assertNotIn("Nhận xe điện", fb_caption)
        self.assertNotIn("Nhận khách nước ngoài", fb_caption)

    def test_extracts_hanoi_listing_without_using_sender_as_title(self):
        result = self.processor.extract_room_info(
            "Mã ST540\n"
            "🔥 CÒN DUY NHẤT P301 – STUDIO 30m² GẦN BÁCH KINH XÂY 🔥\n"
            "🏡 Địa chỉ: 176 Trương Định, Hoàng Mai, Hà Nội ⏰ Trống: P301\n"
            "💰 Giá thuê: 4,5 triệu/tháng\n"
            "✅ Nội thất: Điều hòa, nóng lạnh, giường, tủ quần áo"
        )

        self.assertIn("STUDIO", result["title"])
        self.assertEqual(result["address"], "176 Trương Định, Hoàng Mai, Hà Nội")
        self.assertEqual(result["district"], "Hoàng Mai")
        self.assertEqual(result["city"], "Hà Nội")

    def test_does_not_infer_unknown_city_or_reverse_negative_conditions(self):
        result = self.processor.extract_room_info(
            "Studio ở ngõ 381 Nguyễn Khang - Cầu Giấy\n"
            "Giá 8tr5\n"
            "Không xe điện\n"
            "Không nhận khách nước ngoài"
        )

        self.assertEqual(result["city"], "Hà Nội")
        self.assertFalse(result["accepts_electric_vehicles"])
        self.assertFalse(result["accepts_foreigners"])

    def test_title_skips_listing_metadata_and_only_accepts_explicit_vehicle_rule(self):
        result = self.processor.extract_room_info(
            "Mã Q106 🌹 cao\n"
            "Địa chỉ: Ngõ 219 Định Công Thượng, Hoàng Mai\n"
            "Giá: 5tr\n"
            "Loại phòng: Studio\n"
            "Sạc xe điện VinFast: 200k/tháng"
        )

        self.assertIn("Hoàng Mai", result["title"])
        self.assertFalse(result["accepts_electric_vehicles"])

        positive = self.processor.extract_room_info(
            "Studio Cầu Giấy\nNhận xe điện\nNhận khách nước ngoài"
        )
        self.assertTrue(positive["accepts_electric_vehicles"])
        self.assertTrue(positive["accepts_foreigners"])

    def test_q06_is_not_district_6(self):
        result = self.processor.extract_room_info(
            "Mã Q06\n"
            "Địa chỉ: Ngõ 219 Định Công Thượng, Hoàng Mai\n"
            "Giá: 5tr\n"
            "Loại phòng: Studio"
        )
        self.assertEqual(result["district"], "Hoàng Mai")
        self.assertEqual(result["city"], "Hà Nội")

        q6_result = self.processor.extract_room_info("Studio Q6 giá 4tr")
        self.assertEqual(q6_result["district"], "Quận 6")
        self.assertEqual(q6_result["city"], "TP. Hồ Chí Minh")

    def test_extracts_electric_vehicle_fee_for_listing_details(self):
        cases = (
            ("Nhận xe điện: 100k/tháng", "Có (100k/tháng)"),
            ("Nhận xe điện (100k/người)", "Có (100k/người)"),
            ("Xe điện: 200k/xe/tháng", "Có (200k/xe/tháng)"),
            ("Nhận xe điện: 200k/th", "Có (200k/tháng)"),
            ("Nhận xe điện 200k/1 tháng", "Có (200k/tháng)"),
            ("Nhận xe điện đổi pin, không sạc - phí 200k/tháng", "Có (200k/tháng)"),
            ("Có nhận xe điện - miễn phí tiền nhà tháng 11", "Có"),
            ("Xe điện miễn phí", "Có (miễn phí)"),
            ("Không nhận xe điện", "Không"),
            ("K nhận xe điện", "Không"),
            ("Không nhận nuôi pet + xe điện", "Không"),
            ("Sạc xe điện VinFast mới: 200k/tháng", ""),
            (
                "Sạc xe điện VinFast mới: 200k/tháng\n"
                "Nhận xe điện VinFast mới (có thu phí sạc)",
                "Có (200k/tháng)",
            ),
        )
        for raw_text, expected in cases:
            with self.subTest(raw_text=raw_text):
                result = self.processor.extract_room_info(raw_text)
                self.assertEqual(
                    result["listing_details"]["electric_vehicles"],
                    expected,
                )

    def test_extracts_extended_fields_from_listing_metadata(self):
        result = self.processor.extract_room_info(
            "Mã ST145\n"
            "🏡 Địa chỉ: Số 16 ngách 47 ngõ 80 Xuân Phương\n"
            "Giá thuê: 3tr7\n"
            "Fix 3tr5\n"
            "HĐ 12 tháng\n"
            "Hoa hồng: 30%\n"
            "Studio\n"
            "Phòng trống: P301, P302\n"
            "Ngày vào: 01/12/2026\n"
            "Thang máy\n"
            "Điện 4k/số\n"
            "Nước 120k/người\n"
            "Mạng 100k/phòng\n"
            "Dịch vụ chung 140k/người\n"
            "Máy giặt chung 80k/tháng\n"
            "Xe 50k/tháng\n"
            "1 cọc 1\n"
            "Tối đa 3 người\n"
            "Không nuôi pet\n"
            "Không xe điện\n"
            "Gần: Đại học\n"
            "- Bách Khoa\n"
            "Không nhận khách nước ngoài"
        )

        details = result["listing_details"]
        self.assertEqual(details["listing_code"], "ST145")
        self.assertEqual(details["address_number"], "Số 16 ngách 47 ngõ 80")
        self.assertEqual(details["alley"], "80")
        self.assertEqual(details["address_detail"], "Xuân Phương")
        self.assertEqual(details["fix_price"], 3500000)
        self.assertEqual(details["commission_percent"], 30)
        self.assertEqual(details["lease_months"], 12)
        self.assertEqual(details["room_type"], "STUDIO")
        self.assertEqual(details["vacant_rooms"], "P301, P302")
        self.assertEqual(details["available_date"], "2026-12-01")
        self.assertEqual(details["elevator"], "Có")
        self.assertEqual(details["electric_fee"], 4000)
        self.assertEqual(details["water_fee"], 120000)
        self.assertEqual(details["water_unit"], "người")
        self.assertEqual(details["internet_fee"], 100000)
        self.assertEqual(details["common_service_fee"], 140000)
        self.assertEqual(details["common_service_unit"], "người")
        self.assertEqual(details["washing_machine_fee"], 80000)
        self.assertEqual(details["parking_fee"], 50000)
        self.assertEqual(details["deposit_terms"], "1 cọc 1")
        self.assertEqual(details["max_occupants"], 3)
        self.assertEqual(details["pets"], "Không")
        self.assertEqual(details["electric_vehicles"], "Không")
        self.assertEqual(details["foreign_guests"], "Không nhận")
        self.assertEqual(details["nearby"], "Đại học; Bách Khoa")

    def test_alley_field_only_extracts_explicit_ngo(self):
        for address in (
            "Số nhà 30 ngách 92 tổ 6 Nghĩa Lộ",
            "Hẻm 12 Nguyễn Trãi",
        ):
            with self.subTest(address=address):
                result = self.processor.extract_room_info(
                    f"Cho thuê phòng\nĐịa chỉ: {address}\nGiá: 3 triệu"
                )
                self.assertEqual(result["listing_details"]["alley"], "")

    def test_address_detail_excludes_numbers_parenthetical_notes_and_promotions(self):
        result = self.processor.extract_room_info(
            "Cho thuê phòng\n"
            "Địa chỉ: Ngõ 426 ngách 48 nhà số 1, "
            "( Có nhận xe điện ) - MIỄN PHÍ TIỀN NHÀ T11\n"
            "Giá: 3 triệu"
        )

        self.assertEqual(
            result["listing_details"]["address_number"],
            "Ngõ 426 ngách 48 nhà số 1",
        )
        self.assertEqual(result["listing_details"]["address_detail"], "")

    def test_address_detail_removes_slashes_and_address_terms(self):
        result = self.processor.extract_room_info(
            "Cho thuê phòng\n"
            "Địa chỉ: Số 1 ngõ 2 phòng: Nhà số ngách ngõ / Cầu Giấy Hà Nội\n"
            "Giá: 3 triệu"
        )

        self.assertEqual(
            result["listing_details"]["address_detail"],
            "Cầu Giấy Hà Nội",
        )

    def test_vacant_rooms_ignores_room_type_and_listing_description(self):
        raw_text = (
            "Phòng : Studio 🎍 Thang Bộ ❣Nội thất : Điều hòa, nóng lạnh, giường tủ, "
            "kệ bếp, máy giặt chung ❣Dịch vụ : Điện: 4k/ số Nước: chia đầu người. "
            "Internet: 100k/ phòng Phí dịch vụ: 140k/người/tháng (máy giặt, dọn vs, "
            "điện chung, rác...) 🛑 Lưu ý: - Thanh toán 1 cọc 1 - Không nhận xe điện, "
            "cho nuôi PET, - Không nhận khách nước ngoài - Giới hạn 2 xe/phòng"
        )
        result = self.processor.extract_room_info(raw_text)

        self.assertEqual(result["listing_details"]["vacant_rooms"], "")

    def test_vacant_room_codes_stop_before_other_inline_fields(self):
        result = self.processor.extract_room_info(
            "Phòng trống: P301, P302 Phòng: Studio 301 Nội thất: Giường, tủ"
        )

        self.assertEqual(result["listing_details"]["vacant_rooms"], "P301, P302")

    def test_parses_foreign_guest_and_pet_acceptance(self):
        result = self.processor.extract_room_info(
            "Studio\nNhận khách nước ngoài\nNhận nuôi pet"
        )

        self.assertTrue(result["accepts_foreigners"])
        self.assertEqual(result["listing_details"]["foreign_guests"], "Có")
        self.assertEqual(result["listing_details"]["pets"], "Có")

    def test_extracts_1n1k_as_room_type(self):
        result = self.processor.extract_room_info(
            "Cho thuê căn hộ 1N1K, diện tích 35m2"
        )

        self.assertEqual(result["listing_details"]["room_type"], "1N1K")

    def test_extra_fees_skip_non_cost_mentions(self):
        result = self.processor.extract_room_info(
            "Diện tích 30m2\n"
            "Vị trí gần các tuyến đường và trường học\n"
            "Điện: 4.000đ/số * Nước: 120.000đ/người * "
            "Dịch vụ chung: 150.000đ/người * Không xe điện"
        )

        self.assertIn("Điện: 4.000đ/số", result["extra_fees"])
        self.assertIn("Nước: 120.000đ/người", result["extra_fees"])
        self.assertNotIn("Diện tích", result["extra_fees"])
        self.assertNotIn("Không xe điện", result["extra_fees"])

    def test_duplex_listing_extraction_without_address_leakage(self):
        raw_text = (
            "👉604, 504 giá duplex 6.200.000 đ 📌Thang Máy 🏆Nội thất : Full đồ như ảnh "
            "🏆Dịch vụ : Điện 4k/số, Nước 32k/1 khối, Mạng 100k/phòng, Dịch vụ 120k/ng "
            "Hợp đồng tối thiểu 12 Tháng.Không cho thuê 3-6 Tháng. Lưu Ý :không cho nuôi chó."
            "Không cho người nước ngoài thuê .Không bỏ thiết bị trong phòng. K xe điện ⭐Lưu ý: - Đóng 1 cọc 1 - HĐ 12T"
        )
        result = self.processor.extract_room_info(raw_text)

        # Cột địa chỉ phải hoàn toàn sạch (trống vì tin không có địa chỉ)
        self.assertEqual(result["address"], "")
        self.assertEqual(result["listing_details"]["address_number"], "")
        self.assertEqual(result["listing_details"]["alley"], "")
        self.assertEqual(result["listing_details"]["address_detail"], "")

        # Các trường khác bóc tách chính xác
        self.assertEqual(result["price"], "6.2 triệu/tháng")
        self.assertEqual(result["listing_details"]["fix_price"], 6200000)
        self.assertEqual(result["listing_details"]["room_type"], "DUPLEX")
        self.assertEqual(result["listing_details"]["vacant_rooms"], "604, 504")
        self.assertEqual(result["listing_details"]["elevator"], "Có")
        self.assertEqual(result["listing_details"]["electric_fee"], 4000)
        self.assertEqual(result["listing_details"]["water_fee"], 32000)
        self.assertEqual(result["listing_details"]["internet_fee"], 100000)
        self.assertEqual(result["listing_details"]["common_service_fee"], 120000)
        self.assertEqual(result["listing_details"]["common_service_unit"], "người")
        self.assertEqual(result["listing_details"]["lease_months"], 12)
        self.assertEqual(result["listing_details"]["pets"], "Không")
        self.assertEqual(result["listing_details"]["electric_vehicles"], "Không")
        self.assertFalse(result["accepts_foreigners"])
        self.assertEqual(result["listing_details"]["deposit_terms"], "1 cọc 1")

    def test_ignores_out_of_stock_messages(self):
        out_of_stock_samples = [
            (
                "@Nguyễn Thị Huệ Mã ST561\n"
                "🌹 20%\n"
                "💰 Trống 1 Phòng giá 4tr\n"
                "⛳️ Số 9 ngõ 78 Lê Thanh Nghị, đi bộ đi hết PHÒNG❌❌❌❌"
            ),
            "❌Hết Studio ❌",
            "@Nguyễn Thu Hương hết em",
            "@Phương Nguyễn hết rồi chị ạ",
            "60 phú đô hết",
            "Miêu nha hết",
            "67 thái thịnh full",
            "ngõ 46 Phạm Ngọc Thạch - full",
            "132 Hoa Bằng full P",
            (
                "Lan Gấu\n"
                "Hh 40 Số 1 ngõ 132 Hoa Bằng, Cầu Giấy 👉 Thiết kế: 6 tầng - thang máy\n"
                "132 Hoa Bằng full P"
            ),
            (
                "Ngọc Ánh\n"
                "Mã A373 🌹 vừa 🏢 Địa chỉ : Ngõ 67 Thái Thịnh - Thịnh Quang - Đống Đa\n"
                "67 thái thịnh full"
            ),
            "Căn này đã cọc rồi nhé mọi người",
            "Phòng 301 đã chốt",
            "Mã ST123 đã hết phòng",
            "hết phòng",
            "Full phòng rồi mn",
        ]
        for msg in out_of_stock_samples:
            with self.subTest(msg=msg):
                self.assertTrue(is_out_of_stock_message(msg))
                self.assertTrue(is_ignorable_message(msg))

        valid_listing_samples = [
            "Mã Q199 🌹 max (Hh áp dụng đến hết 31/11/2026 cho toàn mã Q199)\n🏢 Địa chỉ: Mễ Trì Thượng",
            "💰 Giá : 4tr5 (Hỗ trợ 4tr đến hết 2026)\nĐịa chỉ: Cầu Giấy",
            "Full nội thất: điều hoà, nóng lạnh, giường, tủ\nGiá 5tr",
            "Nội thất: full\nGiá: 3tr5\nĐịa chỉ: Cầu Giấy",
            "Trang bị: full đồ\nGiá: 4tr",
            "Phòng Studio. 25m2. Full đồ .Ko giới hạn người và xe",
            "376 Thụy Khuê, 101 Trích Sài phòng 1N1K 5tr8 ở được luôn -\nPhòng tầng 3\nSố 8 ngách 378/28, đi thẳng ngõ 376",
            "Check in cuối tháng hoặc hết tháng 11 vào ở\nĐịa chỉ: Thanh Xuân",
            "Thanh toán 1 cọc 1 - HĐ 12 tháng",
            "Cọc 1 đóng 3 tháng hợp đồng 1 năm",
        ]
        for msg in valid_listing_samples:
            with self.subTest(msg=msg):
                self.assertFalse(is_out_of_stock_message(msg))

    def test_ignores_master_lease_solicitations(self):
        user_sample = (
            "Mình chuyên đi thầu những tòa ccmn, các bạn sale, các bạn hỏi chủ xem "
            "họ có cho thầu cả tòa k, nếu có thì xin số chủ cho mình, chốt được mình "
            "gửi tối thiểu 5 đến 20tr mỗi tòa. lh: 0965553832"
        )
        samples = [
            user_sample,
            user_sample + ", https://zalo.me/g/lylxuui8cz00ixcegxhc",
            "Bên mình nhận thầu lại cả tòa ccmn khu vực Cầu Giấy, hoa hồng 10-20tr cho môi giới. LH 0912345678",
            "Chuyên đi thầu ccmn, anh em có nguồn ới mình",
        ]
        for msg in samples:
            with self.subTest(msg=msg):
                self.assertTrue(is_ignorable_message(msg))

    def test_extract_price_ignores_distance_area_and_street_m(self):
        # Case id 389: (500m ra Nguyễn Trãi) không được nhận nhầm là 500 triệu
        msg_389 = (
            "🌹50%         Mã NVH36\n"
            "🏠Địa chỉ :   Số nhà 42C Ngõ 95 Cự Lộc, Thanh Xuân (500m ra Nguyễn Trãi)\n"
            "⏰ Trống ở đc luôn\n"
            "P202 - 6tr5 \n"
            "P501 - 6tr5 \n"
            "🔷 2N\n"
        )
        res_389 = self.processor.extract_room_info(msg_389)
        self.assertEqual(res_389["price"], "6.5 triệu/tháng")
        self.assertEqual(res_389["listing_details"]["fix_price"], 6500000)

        # Case diện tích m2 không bị nhận nhầm thành triệu (35m2 -> 35.2 triệu)
        msg_area = "💰- căn 1n1k 35m2 - 7,5 triệu/thang\nĐịa chỉ: Đại Linh, Đại Mỗ"
        res_area = self.processor.extract_room_info(msg_area)
        self.assertEqual(res_area["price"], "7.5 triệu/tháng")
        self.assertEqual(res_area["listing_details"]["fix_price"], 7500000)

        # Case 296 Minh Khai sau từ khóa Cho Thuê không bị nhận nhầm thành 296M (296 triệu)
        msg_street = (
            "Mã ST915. Cho Thuê CCMN 296 Minh Khai - cách Bách Kinh Xây hơn 1km\n"
            "💰Giá 4tr2 p502 tầng 5 DT: 30m2\n"
        )
        res_street = self.processor.extract_room_info(msg_street)
        self.assertEqual(res_street["price"], "4.2 triệu/tháng")
        self.assertEqual(res_street["listing_details"]["fix_price"], 4200000)

        # Case diện tích viết thiếu số 2 (40m có ban công) không bị nhận nhầm là 40 triệu
        msg_40m = "Địa chỉ: 1194 Đường Láng\nNội thất: 40m có ban công."
        res_40m = self.processor.extract_room_info(msg_40m)
        self.assertEqual(res_40m["price"], "")
        self.assertEqual(res_40m["listing_details"]["fix_price"], 0)

    def test_extract_price_address_and_malformed_numbers_regressions(self):
        # Case diện tích nằm cùng dòng giá (chữ 'diện tích' chứa 'dien' không được làm bỏ qua dòng giá)
        msg_211 = (
            "🌹40% hđ 9-12 tháng🌹\n"
            "🏠 Địa chỉ : số 10 ngõ 93 Trung Kính, Cầu Giấy\n"
            "💥Giá chốt:\n"
            "Phòng ban công: 7tr2 ( Phòng diện tích 30m2)\n"
        )
        res_211 = self.processor.extract_room_info(msg_211)
        self.assertEqual(res_211["price"], "7.2 triệu/tháng")

        # Case 'giá 6M' sau từ khóa giá rõ ràng
        msg_209 = (
            "Số 3 ngõ 12 Mễ Trì Hạ - Nam Từ Liêm\n"
            "💵 p301 giá 6M -\n"
        )
        res_209 = self.processor.extract_room_info(msg_209)
        self.assertEqual(res_209["price"], "6 triệu/tháng")
        self.assertEqual(res_209["listing_details"]["fix_price"], 6000000)

        # Case địa chỉ dạng 'Số 40, Ngõ 230 Mễ Trì Thượng' hoặc 'Tại 67 Đình Thôn'
        msg_345 = (
            "Hh 40\n"
            "Số 40, Ngõ 230 Mễ Trì Thượng\n"
            "Check in 1/1\n"
        )
        res_345 = self.processor.extract_room_info(msg_345)
        self.assertEqual(res_345["address"], "Số 40, Ngõ 230 Mễ Trì Thượng")

        msg_361 = "CHDV Tại 67 Đình Thôn - Mỹ Đình - Nam Từ Liêm\nGiá 4tr7\n"
        res_361 = self.processor.extract_room_info(msg_361)
        self.assertEqual(res_361["address"], "67 Đình Thôn - Mỹ Đình - Nam Từ Liêm")

        # Case số tiền lỗi dấu chấm/phẩy liên tiếp không gây crash Decimal InvalidOperation
        msg_malformed = (
            "Địa chỉ: Số 5 ngõ 10 Láng Hạ\n"
            "Giá 4tr5\n"
            "fix: ..\n"
            "Điện: ... /số\n"
            "Nước: 35.000./khối\n"
        )
        res_malformed = self.processor.extract_room_info(msg_malformed)
        self.assertEqual(res_malformed["price"], "4.5 triệu/tháng")
        self.assertTrue(is_ignorable_message(None))

    def test_q_codes_not_parsed_as_numbered_districts_or_hcm(self):
        for code in ("Q19", "Q24", "Q17", "Q12", "Q35", "Q98"):
            raw = (
                f"Mã {code} 🌷 40% HĐ 12TH\n"
                "🏠 Địa chỉ: Số nhà 6 ngõ 124/1 Phú Mỹ\n"
                "― Phường - Xã / Quận - Huyện: Mỹ Đình / Nam Từ Liêm\n"
                "💰 Giá: 5tr5\n"
            )
            res = self.processor.extract_room_info(raw)
            self.assertEqual(res["district"], "Nam Từ Liêm", msg=f"Failed for {code}")
            self.assertEqual(res["city"], "Hà Nội", msg=f"Failed for {code}")

        # Mã Q17 không có tên quận Hà Nội cũng không được gán thành Quận 17 / TP. Hồ Chí Minh
        res_no_hanoi_kw = self.processor.extract_room_info(
            "Mã Q17 🌷 30% HĐ 12TH\n🏠 Địa chỉ: 184 Hoa Bằng\n💰 Giá: 3tr3\n"
        )
        self.assertEqual(res_no_hanoi_kw["district"], "")
        self.assertEqual(res_no_hanoi_kw["city"], "")

    def test_extract_address_ignores_slang_dc_and_parses_slash_address_and_fees(self):
        # Case ID 1406: 'ở dc ngay )' không được khớp nhầm thành địa chỉ 'ngay )'
        msg_1406 = (
            "Mã NVH10\n"
            "🏠 Số Nhà 100 ngõ 23 Xuân La - 445/46 Lạc Long Quân ( Oto đỗ cửa )\n"
            "💰Giá: 4tr2  ( full đồ ở dc ngay )\n"
        )
        res_1406 = self.processor.extract_room_info(msg_1406)
        self.assertEqual(
            res_1406["address"],
            "Số Nhà 100 ngõ 23 Xuân La - 445/46 Lạc Long Quân ( Oto đỗ cửa )",
        )

        # Case 👉 1/70/1395 giải phóng: nhận candidate, bóc đúng địa chỉ, điện 3k8, internet 100k
        from src.zalo_collector import ZaloCollector

        msg_gp = (
            "👉 1/70/1395 giải phóng.\n"
            "- 3010 studio giá 3tr8 ( ở luôn  )\n"
            "- điện 3k8/số\n"
            "- nước 100k/ng\n"
            "- DV 100k/ng\n"
            "- internet 100k/p\n"
            "- máy giặt chung 50k/ng\n"
            "- xe 50k/xe\n"
        )
        self.assertTrue(ZaloCollector._is_room_listing_candidate(msg_gp))
        res_gp = self.processor.extract_room_info(msg_gp)
        self.assertEqual(res_gp["address"], "1/70/1395 giải phóng")
        self.assertEqual(res_gp["price"], "3.8 triệu/tháng")
        self.assertEqual(res_gp["listing_details"]["electric_fee"], 3800)
        self.assertEqual(res_gp["listing_details"]["internet_fee"], 100000)

    def test_max_occupants_gioi_han(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5 (giới hạn 4 người)")
        self.assertEqual(res["listing_details"]["max_occupants"], 4)

    def test_motorbike_limit(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5, 2 xe máy, xe: 100k/xe")
        self.assertEqual(res["listing_details"]["motorbike_limit"], "2 xe máy")

        res_typo = self.processor.extract_room_info("Phòng 302 - 4tr5 (giới hạn 2 xe mấy)")
        self.assertEqual(res_typo["listing_details"]["motorbike_limit"], "2 xe mấy")

        res_empty = self.processor.extract_room_info("Phòng 303 - 4tr5, điện 4k")
        self.assertEqual(res_empty["listing_details"]["motorbike_limit"], "")
        self.assertEqual(res_empty["listing_details"]["electric_fee"], 4000)

    def test_pccc(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5, có PCCC đầy đủ, khóa vân tay")
        self.assertEqual(res["listing_details"]["pccc"], "pccc")

        res_empty = self.processor.extract_room_info("Phòng 302 - 4tr5, điện 4k")
        self.assertEqual(res_empty["listing_details"]["pccc"], "")

    def test_available_date_standalone(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5, 30/12 vào ở")
        self.assertRegex(res["listing_details"]["available_date"], r"^\d{4}-12-30$")

    def test_multi_room_and_multi_price(self):
        text = (
            "Mã Q25\n"
            "Địa chỉ: ngách 37/16, Ngõ 205 Xuân Đỉnh\n"
            "Giá:\n"
            "― 5tr2: P201 (35m2)\n"
            "― 4tr3: P203 (28m2)\n"
        )
        res = self.processor.extract_room_info(text)
        self.assertEqual(res["area"], "35m2, 28m2")
        self.assertEqual(res["listing_details"]["vacant_rooms"], "P201, P203")
        self.assertEqual(res["listing_details"]["fix_price"], "4300000 - 5200000")

    def test_electric_vehicle_fee_without_colon(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5, xe điện 150k/xe")
        self.assertEqual(res["listing_details"]["electric_vehicles"], "Có (150k/xe)")

    def test_electric_vehicle_allow_parking(self):
        res = self.processor.extract_room_info("Phòng 301 - 4tr5, có cho để xe điện")
        self.assertEqual(res["listing_details"]["electric_vehicles"], "Có")

    def test_multi_price_without_bullets_and_motorbike_limit(self):
        msg = (
            "Mã ST1061\n"
            "Địa chỉ: Số 157 Bằng B, Hoàng Mai, Hà Nội.\n"
            "Thời gian nhận phòng: Từ 1/1/2027.\n"
            "Giá :\n"
            "Gác xép : 3tr6 trục 04 từ tầng 2-6\n"
            "Studio :\n"
            "3tr8 từ tầng 2-6 trục 03,05\n"
            "3tr9 cửa sổ to trục 01,02 tầng 3,4,5\n"
            "Gửi xe: Giới hạn 3 xe, có nhận xe điện (150k/xe).\n"
            "Tối đa 3 người, 3 xe."
        )
        res = self.processor.extract_room_info(msg)
        self.assertEqual(res["listing_details"]["fix_price"], "3600000 - 3900000")
        self.assertEqual(res["listing_details"]["motorbike_limit"], "3 xe")
        self.assertEqual(res["listing_details"]["electric_vehicles"], "Có (150k/xe)")

    def test_id_470_multi_price_nearby_and_vacant_rooms(self):
        msg = (
            "Mã M19\n\n"
            "🌷 40% HĐ 12TH\n\n"
            "🏠 Địa chỉ: Nhà số 35 ngõ 273 Cổ Nhuế\n\n"
            "⏳ Vào được luôn.\n\n"
            "― Phường - Xã / Quận - Huyện: Cổ Nhuế 2 / Bắc Từ Liêm\n\n"
            "💳 Giá:\n\n"
            "― 9tr6: Duplex 3 ngủ 1 khách 1 wc (60m2)\n"
            "― 4tr8: P304 (studio, 25m2)\n\n"
            "✧ Thang máy.\n"
            "✧ Nội thất: Giường, tủ quần áo, tủ bếp trên dưới, điều hòa, nóng lạnh, tủ lạnh, máy giặt, bếp từ, hút mùi.\n"
            "✧ Dịch vụ: Điện 4k/số, nước 120k/người, internet 80k/người, dịch vụ chung 150k/người.\n\n"
            "🛑 Lưu ý:\n\n"
            "▸ Thanh toán 01 tháng, cọc 01 tháng. Ký hợp đồng 12 tháng.\n"
            "▸ Giới hạn 6 người, 3 xe máy đối với phòng 2 ngủ và phòng 3 ngủ. Giới hạn 4 người, 2 xe máy đối với phòng 1 ngủ và phòng studio.\n"
            "▸ Có nhận xe điện, phí sạc xe điện 200k/tháng.\n"
            "▸ Không nuôi động vật. Không nhận khách nước ngoài.\n"
            "▸ Ngõ ô tô đỗ, cách bãi xe ô tô 300m."
        )
        res = self.processor.extract_room_info(msg)
        self.assertEqual(res["price"], "9.6 triệu/tháng, 4.8 triệu/tháng")
        self.assertEqual(res["listing_details"]["nearby"], "Ngõ ô tô đỗ, cách bãi xe ô tô 300m.")
        self.assertEqual(res["listing_details"]["vacant_rooms"], "2")
        self.assertEqual(res["listing_details"]["room_type"], "3N1K")

    def test_vacant_rooms_count_formats_as_np(self):
        res = self.processor.extract_room_info("Phòng trọ Cầu Giấy\nTrống 2p ở luôn\nGiá 4tr")
        self.assertEqual(res["listing_details"]["vacant_rooms"], "2p")

    def test_room_type_ngu_khach_normalized_to_nk(self):
        for text, expected in [
            ("Phòng 2 ngủ 1 khách giá 6tr", "2N1K"),
            ("Phòng 2n1k giá 6tr", "2N1K"),
            ("Phòng 3 ngủ 1 khách giá 9tr", "3N1K"),
        ]:
            res = self.processor.extract_room_info(text)
            self.assertEqual(res["listing_details"]["room_type"], expected)

    def test_extracts_standalone_nv_home_listing_code_without_ma_prefix(self):
        cases = [
            (
                "Hh50% dẫn +5%.   NVH452\n\n🏠 CHO THUÊ PHÒNG FULL ĐỒ\n✅ Địa chỉ số 35 ngõ 192 đường kim giang",
                "NVH452",
            ),
            (
                "Hi\n🌹50%12th ctv dẫn + 5%     NVH327\n🏠Địa chỉ: số nhà 28D ngõ 32 phố Hạ Yên Quyết",
                "NVH327",
            ),
            (
                "🌹40% ctv dẫn + 5%           mã NVH229\n🏠Địa chỉ: Số 20 ngõ 262B Nguyễn Trãi, Thanh Xuân",
                "NVH229",
            ),
            (
                "Hh50%12th dẫn +5%.\n🏠 CHO THUÊ PHÒNG\nĐịa chỉ số 35 ngõ 192 đường kim giang",
                "",
            ),
        ]
        for text, expected in cases:
            res = self.processor.extract_room_info(text)
            self.assertEqual(res["listing_details"]["listing_code"], expected)

    def test_extracts_common_service_fee_with_dvu_prefix(self):
        res = self.processor.extract_room_info(
            "Phòng trọ Cầu Giấy\nGiá 4tr\nDvu 100k/người"
        )
        self.assertEqual(res["listing_details"]["common_service_fee"], 100000)
        self.assertEqual(res["listing_details"]["common_service_unit"], "người")

    def test_extracts_missed_fields_from_452_471_patterns(self):
        res_452 = self.processor.extract_room_info(
            "Mã A244\nĐịa chỉ : số 160 Nguyễn Ngọc Nại - Thanh Xuân\n"
            "Trống : Đang trống (11 phòng)\nGiá : 4tr8\n"
            "có chỗ để xe riêng biệt\nKHÔNG nhận khách nước ngoài"
        )
        self.assertEqual(res_452["listing_details"]["vacant_rooms"], "11p")
        self.assertEqual(res_452["listing_details"]["pets"], "")
        self.assertEqual(res_452["listing_details"]["foreign_guests"], "Không nhận")

        res_454 = self.processor.extract_room_info(
            "Địa chỉ : 30 ngõ 118 Tân Triều - Thanh Trì\nGiá : 3tr8\nCầu thang : bộ"
        )
        self.assertEqual(res_454["district"], "Thanh Trì")
        self.assertEqual(res_454["listing_details"]["elevator"], "Không")

        res_461 = self.processor.extract_room_info(
            "Địa chỉ: Số 20 ngõ 262B Nguyễn Trãi, Thanh Xuân\nGiá 5tr5\n"
            "Giặt sấy 100k/ng\nNhận khách nc ngoài và hd ngắn hạn"
        )
        self.assertEqual(res_461["listing_details"]["washing_machine_fee"], 100000)
        self.assertEqual(res_461["listing_details"]["foreign_guests"], "Có")

        res_465 = self.processor.extract_room_info(
            "Vị trí số 23 ngõ 17 phú kiều\n"
            "vị trí ngay trường dh công nghệ đông Á ,FPT\n"
            "để xe miễn phí\n+ MG & Vs 80k/N\nGiá 2tr vào ở luôn"
        )
        self.assertEqual(res_465["listing_details"]["common_service_fee"], 80000)
        self.assertEqual(res_465["listing_details"]["common_service_unit"], "người")
        self.assertEqual(res_465["listing_details"]["parking_fee"], 0)
        self.assertEqual(res_465["listing_details"]["available_date"], "luôn")
        self.assertIn("đông Á", res_465["listing_details"]["nearby"])

        res_469 = self.processor.extract_room_info(
            "Địa chỉ: Nhà số 599 Thụy Khuê\nKhông nuôi động vật."
        )
        self.assertEqual(res_469["listing_details"]["pets"], "Không")

    def test_merges_water_fee_and_unit_into_water_column(self):
        from src.local_processor import LISTING_DETAIL_LABELS, format_water

        self.assertEqual(LISTING_DETAIL_LABELS.get("water"), "Nước")
        self.assertNotIn("water_fee", LISTING_DETAIL_LABELS)
        self.assertNotIn("water_unit", LISTING_DETAIL_LABELS)
        self.assertEqual(format_water(100000, "người"), "100000/người")
        self.assertEqual(format_water(35000, ""), "35000")
        self.assertEqual(format_water("", "số/khối"), "số/khối")
        self.assertEqual(format_water("", ""), "")

        res = self.processor.extract_room_info(
            "Địa chỉ: 123 Cầu Giấy\nGiá 4tr\nNước 100k/người"
        )
        self.assertEqual(res["listing_details"]["water"], "100000/người")

    def test_merges_common_service_fee_and_unit_into_common_service_column(self):
        from src.local_processor import LISTING_DETAIL_LABELS, format_fee_with_unit

        self.assertEqual(LISTING_DETAIL_LABELS.get("common_service"), "Dịch vụ chung")
        self.assertNotIn("common_service_fee", LISTING_DETAIL_LABELS)
        self.assertNotIn("common_service_unit", LISTING_DETAIL_LABELS)
        self.assertEqual(format_fee_with_unit(150000, "người"), "150000/người")

        res = self.processor.extract_room_info(
            "Địa chỉ: 123 Cầu Giấy\nGiá 4tr\nDịch vụ chung 150k/người"
        )
        self.assertEqual(res["listing_details"]["common_service"], "150000/người")

    def test_format_fee_k_and_combined_display(self):
        from src.local_processor import format_combined_fee_display, format_fee_k

        self.assertEqual(format_fee_k(4000), "4k")
        self.assertEqual(format_fee_k(3800), "3.8k")
        self.assertEqual(format_fee_k(35000), "35k")
        self.assertEqual(format_fee_k(100000), "100k")
        self.assertEqual(format_fee_k(150000), "150k")
        self.assertEqual(format_fee_k(0), 0)
        self.assertEqual(format_combined_fee_display("35000/số/khối"), "35k/số/khối")
        self.assertEqual(format_combined_fee_display("120000/người"), "120k/người")
        self.assertEqual(format_combined_fee_display("150000/người"), "150k/người")
        self.assertEqual(format_combined_fee_display("35000"), "35k")
        self.assertEqual(format_combined_fee_display("150000"), "150k")

    def test_extracts_water_internet_and_common_service_without_unit_slash(self):
        from src.google_sheets import _extract_room_column_value
        from src.local_processor import format_combined_fee_display, format_fee_k

        res = self.processor.extract_room_info(
            "Địa chỉ: 123 Cầu Giấy\n"
            "Giá 4tr\n"
            "dịch vụ chung 150k\n"
            "nước 35k\n"
            "net 100k"
        )
        details = res["listing_details"]
        self.assertEqual(details["common_service_fee"], 150000)
        self.assertEqual(details["common_service_unit"], "")
        self.assertEqual(details["common_service"], "150000")
        self.assertEqual(details["water_fee"], 35000)
        self.assertEqual(details["water_unit"], "")
        self.assertEqual(details["water"], "35000")
        self.assertEqual(details["internet_fee"], 100000)

        # Kiểm tra hiển thị dạng 'k' trên bảng và Google Sheets
        self.assertEqual(format_combined_fee_display(details["common_service"]), "150k")
        self.assertEqual(format_combined_fee_display(details["water"]), "35k")
        self.assertEqual(format_fee_k(details["internet_fee"]), "100k")
        self.assertEqual(_extract_room_column_value(res, "common_service"), "150k")
        self.assertEqual(_extract_room_column_value(res, "water"), "35k")
        self.assertEqual(_extract_room_column_value(res, "internet_fee"), "100k")


if __name__ == "__main__":
    unittest.main()
