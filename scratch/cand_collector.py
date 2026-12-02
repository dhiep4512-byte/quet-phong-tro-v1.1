Created At: 2026-11-20T15:03:15+07:00
Completed At: 2026-11-20T15:03:18+07:00
Created At: 2026-11-20T15:03:15+07:00
Completed At: 2026-11-20T15:03:18+07:00
Showing lines 1-800 of 1655
1: import base64
2: import hashlib
3: import re
4: import time
5: import unicodedata
6: from datetime import datetime, timedelta
7: from pathlib import Path
8: from typing import List, Dict, Any, Callable, Optional
9: from urllib.parse import unquote_to_bytes, urlparse
10: 
11: from src.local_processor import (
12:     is_ignorable_message,
13:     is_sender_metadata_message,
14:     parse_zalo_message_time,
15: )
16: from src.database import (
17:     compute_hash,
18:     get_existing_message_hashes,
19:     get_last_scan_time,
20:     set_last_scan_time,
21:     VIETNAM_TIMEZONE,
22: )
23: 
24: SESSION_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_session"
25: IMAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "zalo_images"
26: MAX_IMAGE_SIZE_BYTES = 20 * 1024 * 1024
27: MIN_PHOTO_DIMENSION = 48
28: PRECEDING_IMAGE_GROUPS = {
29:     "star homes 3 - nguồn hàng",
30:     "nguồn hàng 3m home",
31:     "nguồn hàng 3m home (04)",
32: }
33: FOLLOWING_IMAGE_GROUPS = {
34:     "nguồn hàng - lan gấu home",
35:     "diamond homes 3",
36:     "333 housing- tổng kho phòng trọ hn",
37:     "nguồn phòng nv home",
38:     "nguồn trọ 333land",
39:     "nguồn phòng - ctv - th homes",
40: }
41: PAGE_IMAGE_ADJACENCY_GAPS = {
42:     "nguồn phòng - ctv - th homes": 2,
43:     # NV HOME: có thể có 5-10 ảnh, video duration 00:xx, reaction, sticker mèo xen kẽ
44:     "nguồn phòng nv home": 15,
45:     # LAN GẤU HOME: có video 00:xx, chia trục 01, trục 02 và nhiều ảnh đi sau
46:     "nguồn hàng - lan gấu home": 15,
47:     # DIAMOND HOMES 3: có nhãn Trục 01, Trục 02 và nhiều chùm ảnh theo sau
48:     "diamond homes 3": 15,
49:     # 333 HOUSING: có video 00:xx và nhiều ảnh đi sau
50:     "333 housing- tổng kho phòng trọ hn": 3,
51:     # 333LAND: có video 00:xx và nhiều ảnh đi sau
52:     "nguồn trọ 333land": 10,
53: }
54: 
55: 
56: def is_ignored_image_url(url: str) -> bool:
57:     if not url:
58:         return False
59:     host = (urlparse(url).hostname or "").casefold()
60:     path = urlparse(url).path.casefold()
61:     lowered_url = url.casefold()
62:     return (
63:         lowered_url.startswith(("data:", "blob:"))
64:         or "avatar" in lowered_url
65:         or "emoji" in lowered_url
66:         or "sticker" in lowered_url
67:         or "iconlike" in path
68:         or path.startswith("/api/emoticon/")
69:         or path.startswith("/images/stickers/")
70:         or "/ic_pin_" in path
71:         or host.endswith(("ava-talk.zadn.vn", "qr-talk.zdn.vn"))
72:         or host == "stc-chat.zdn.vn"
73:     )
74: 
75: 
76: def _safe_print(message: str) -> None:
77:     try:
78:         print(message)
79:     except UnicodeEncodeError:
80:         escaped = str(message).encode("ascii", "backslashreplace").decode("ascii")
81:         print(escaped)
82: 
83: 
84: def _normalize_group_label(value: str) -> str:
85:     value = unicodedata.normalize("NFKC", value)
86:     value = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", value)
87:     value = value.translate(str.maketrans({
88:         "\u2010": "-",
89:         "\u2011": "-",
90:         "\u2012": "-",
91:         "\u2013": "-",
92:         "\u2014": "-",
93:         "\u2212": "-",
94:     }))
95:     value = re.sub(r"\s*-\s*", "-", value)
96:     return " ".join(value.split()).casefold()
97: 
98: 
99: def _group_label_matches(candidate_text: str, group_name: str) -> bool:
100:     target = _normalize_group_label(group_name)
101:     for line in candidate_text.splitlines():
102:         label = _normalize_group_label(line)
103:         start = label.find(target)
104:         if start < 0:
105:             continue
106:         prefix = label[:start]
107:         suffix = label[start + len(target):]
108:         unread_badge = re.fullmatch(r"\s*\d+\+\s*", suffix)
109:         if not any(char.isalnum() for char in prefix + suffix) or unread_badge:
110:             return True
111:     return False
112: 
113: 
114: def _group_label_is_truncated_match(candidate_text: str, group_name: str) -> bool:
115:     target = _normalize_group_label(group_name)
116:     for line in candidate_text.splitlines():
117:         label = _normalize_group_label(line)
118:         label = re.sub(r"\s+\d+\+\s*$", "", label)
119:         if label.endswith("..."):
120:             prefix = label[:-3].rstrip()
121:         elif label.endswith("…"):
122:             prefix = label[:-1].rstrip()
123:         else:
124:             continue
125:         if len(prefix) >= 12 and target.startswith(prefix):
126:             return True
127:     return False
128: 
129: 
130: def _is_image_attachment_metadata(raw_text: str) -> bool:
131:     media_labels = {
132:         "ảnh", "hình ảnh", "image", "photo", "video", "hd", "original",
133:         "gửi ảnh original", "gửi ảnh hd", "xem ảnh gốc", "ảnh gốc"
134:     }
135:     reaction_pattern = re.compile(
136:         r"/-[A-Za-z]+|(?<!\w):[-=]?[A-Za-z]+|<3|:[<>=-]?[()]+",
137:         re.IGNORECASE,
138:     )
139:     content_lines = []
140:     for line in raw_text.replace("\xa0", " ").splitlines():
141:         line = line.strip()
142:         if not line or line.casefold() == "tin nhắn":
143:             continue
144:         cleaned_line = reaction_pattern.sub("", line).strip()
145:         cleaned_line = re.sub(
146:             r"^(?:hd|original|ảnh gốc)\s*\|?\s*",
147:             "",
148:             cleaned_line,
149:             flags=re.IGNORECASE,
150:         ).strip()
151:         if not cleaned_line:
152:             continue
153:         if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", cleaned_line):
154:             continue
155:         if cleaned_line.strip("[]() ").casefold() in media_labels:
156:             continue
157:         content_lines.append(line)
158: 
159:     content = "\n".join(content_lines)
160:     return not content or is_sender_metadata_message(content)
161: 
162: 
163: def _is_chat_page_transcript(raw_text: str) -> bool:
164:     lines = [
165:         line.strip().casefold()
166:         for line in str(raw_text or "").replace("\xa0", " ").splitlines()
167:         if line.strip()
168:     ]
169:     if not lines or lines[0] != "tin nhắn":
170:         return False
171: 
172:     marker_count = 0
173:     for line in lines:
174:         if line in {"hôm nay", "hôm qua"}:
175:             marker_count += 1
176:         elif re.fullmatch(r"\+\s*\d+\s+ghim", line):
177:             marker_count += 1
178:         elif "tin nhắn đã được thu hồi" in line or line == "đã thu hồi":
179:             marker_count += 1
180:         elif re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", line):
181:             marker_count += 1
182: 
183:     return marker_count >= 3
184: 
185: 
186: def _click_exact_group(page, group_name: str) -> None:
187:     for attempt in range(8):
188:         matches = page.get_by_text(group_name, exact=True)
189:         for group_element in matches.all():
190:             if group_element.is_visible():
191:                 group_element.click(timeout=2000)
192:                 return
193: 
194:         candidates = [page.get_by_text(group_name, exact=False)]
195:         candidates.extend(
196:             page.locator(selector)
197:             for selector in (".conv-item", ".search-item", "div[data-id]")
198:         )
199:         truncated_matches = {}
200:         for locator in candidates:
201:             for group_element in locator.all():
202:                 if not group_element.is_visible():
203:                     continue
204:                 candidate_text = group_element.inner_text()
205:                 if (
206:                     isinstance(candidate_text, str)
207:                     and _group_label_matches(candidate_text, group_name)
208:                 ):
209:                     group_element.click(timeout=2000)
210:                     return
211:                 if (
212:                     isinstance(candidate_text, str)
213:                     and _group_label_is_truncated_match(candidate_text, group_name)
214:                 ):
215:                     truncated_matches.setdefault(
216:                         _normalize_group_label(candidate_text), group_element
217:                     )
218: 
219:         if len(truncated_matches) == 1:
220:             next(iter(truncated_matches.values())).click(timeout=2000)
221:             return
222: 
223:         if attempt < 7:
224:             time.sleep(0.5)
225: 
226:     raise RuntimeError(f"Không tìm thấy nhóm khớp chính xác: {group_name}")
227: 
228: 
229: def _dedupe_images(images: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
230:     unique_images = []
231:     seen = set()
232:     for image in images:
233:         identity = image.get("path") or image.get("url")
234:         if identity and identity not in seen:
235:             seen.add(identity)
236:             unique_images.append(image)
237:     return unique_images
238: 
239: 
240: def _unmatched_image_message(
241:     group_name: str,
242:     source_messages: List[Dict[str, Any]],
243: ) -> Optional[Dict[str, Any]]:
244:     images = _dedupe_images(
245:         [
246:             image
247:             for message in source_messages
248:             for image in message.get("images", [])
249:         ]
250:     )
251:     errors = [
252:         error
253:         for message in source_messages
254:         for error in message.get("image_errors", [])
255:     ]
256:     if not images and not errors:
257:         return None
258:     return {
259:         "group_name": group_name,
260:         "sender": "Thành viên nhóm",
261:         "raw_text": "\n".join(
262:             message.get("raw_text", "").strip()
263:             for message in source_messages
264:             if message.get("raw_text", "").strip()
265:         ),
266:         "images": images,
267:         "image_errors": errors,
268:         "_unmatched_images": True,
269:     }
270: 
271: 
272: def _normalize_message_text(text: str) -> str:
273:     lines = [
274:         line.strip()
275:         for line in str(text or "").replace("\xa0", " ").splitlines()
276:         if line.strip()
277:     ]
278:     if lines and lines[0].casefold() == "a":
279:         lines.pop(0)
280:     lines = [
281:         re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", "", line).strip()
282:         for line in lines
283:     ]
284:     return " ".join(" ".join(lines).split()).casefold()
285: 
286: 
287: def _is_different_listing_boundary(text: str, current_target_text: str) -> bool:
288:     """Kiểm tra xem một tin nhắn có phải là ranh giới của một bài đăng / bảng giá khác
289:     so với bài đăng hiện đang gom ảnh hay không."""
290:     if not text or not current_target_text:
291:         return False
292: 
293:     norm_text = _normalize_message_text(text)
294:     norm_target = _normalize_message_text(current_target_text)
295: 
296:     # 1. Bảng giá dịch vụ của tòa nhà khác hoặc bài độc lập
297:     if re.search(r"\bbảng\s*giá(?:\s*dịch\s*vụ)?\b", norm_text):
298:         target_first_line = norm_target.splitlines()[0] if norm_target.splitlines() else ""
299:         if "bảng giá" not in target_first_line:
300:             return True
301: 
302:     # 2. Mở đầu bài đăng phòng trọ mới với các biểu tượng đặc trưng
303:     if re.search(r"^(?:💰|🏡|🏠|🎯|🌹|🌷|🌺|✨|\ud83c\udf39)\s*(?:phòng|căn\s*hộ|studio|ccmn|khu|\d+\s*%)", norm_text):
304:         return True
305: 
306:     # 3. Mã tin khác nhau (ví dụ Ts496 vs Ts975, NVH389 vs NVH401)
307:     codes_msg = set(re.findall(r"\b(?:mã|ma)\s*[:\-]?\s*([a-z0-9_\-]+)\b", norm_text))
308:     codes_target = set(re.findall(r"\b(?:mã|ma)\s*[:\-]?\s*([a-z0-9_\-]+)\b", norm_target))
309:     if codes_msg and codes_target and not (codes_msg & codes_target):
310:         return True
311: 
312:     # 4. Địa chỉ rõ ràng sau "địa chỉ:"
313:     addrs_msg = set(re.findall(r"(?:địa\s*chỉ|dia\s*chi)\s*[:\-]?\s*([^,\n]+)", norm_text))
314:     for addr in addrs_msg:
315:         addr_clean = addr.strip()
316:         if len(addr_clean) >= 6 and addr_clean not in norm_target:
317:             return True
318: 
319:     # 5. Tên ngõ / đường / phố rõ ràng khác với bài hiện tại
320:     street_matches = set(re.findall(
321:         r"\b(?:ngõ|ngo|ngách|ngach|đường|duong|phố|pho)\s+([0-9a-z\s/]{3,30}?)(?=[,\n\.\-\(\)]|\s+(?:oto|ô\s*tô|oto\s*đỗ|giá|p\d|phòng|$))",
322:         norm_text
323:     ))
324:     for m in street_matches:
325:         m_str = m.strip()
326:         if len(m_str) >= 6 and not re.fullmatch(r"\d+", m_str) and m_str not in norm_target:
327:             return True
328: 
329:     return False
330: 
331: 
332: def _attach_preceding_images(
333:     messages: List[Dict[str, Any]],
334: ) -> tuple:
335:     pending_messages = []
336:     paired_messages = []
337:     unmatched_messages = []
338:     for source_message in messages:
339:         message = dict(source_message)
340:         if not message.pop("_is_text_candidate", False):
341:             if message.get("images") or message.get("image_errors"):
342:                 pending_messages.append(message)
343:             continue
344: 
345:         # Kiểm tra xem trong pending_messages có tin nào thuộc bài khác không
346:         valid_pending = []
347:         for pending in pending_messages:
348:             p_text = pending.get("raw_text", "")
349:             if _is_different_listing_boundary(p_text, message.get("raw_text", "")):
350:                 # Tin pending này là bài khác -> gửi những pending trước đó ra unmatched
351:                 unmatched = _unmatched_image_message(
352:                     pending.get("group_name", ""),
353:                     valid_pending + [pending],
354:                 )
355:                 if unmatched:
356:                     unmatched_messages.append(unmatched)
357:                 valid_pending = []
358:             else:
359:                 valid_pending.append(pending)
360: 
361:         message["images"] = _dedupe_images(
362:             [
363:                 image
364:                 for pending in valid_pending
365:                 for image in pending.get("images", [])
366:             ]
367:             + message.get("images", [])
368:         )
369:         message["image_errors"] = [
370:             error
371:             for pending in valid_pending
372:             for error in pending.get("image_errors", [])
373:         ] + message.get("image_errors", [])
374:         pending_messages = []
375:         paired_messages.append(message)
376:     if pending_messages:
377:         unmatched = _unmatched_image_message(
378:             pending_messages[0].get("group_name", ""),
379:             pending_messages,
380:         )
381:         if unmatched:
382:             unmatched_messages.append(unmatched)
383:     return paired_messages, unmatched_messages
384: 
385: 
386: def _attach_following_images(
387:     messages: List[Dict[str, Any]],
388: ) -> tuple:
389:     paired_messages = []
390:     unmatched_messages = []
391:     current_target = None
392:     previous_target = None
393: 
394:     for source_message in messages:
395:         message = dict(source_message)
396:         message["images"] = list(source_message.get("images", []))
397:         message["image_errors"] = list(source_message.get("image_errors", []))
398:         if message.pop("_is_text_candidate", False):
399:             previous_target = current_target
400:             paired_messages.append(message)
401:             current_target = paired_messages[-1]
402:         elif current_target is not None:
403:             raw_text = message.get("raw_text", "")
404:             if _is_different_listing_boundary(raw_text, current_target.get("raw_text", "")):
405:                 # Gặp ranh giới bài viết/bảng giá khác -> Đóng target ngay
406:                 current_target = None
407:                 if message.get("images") or message.get("image_errors"):
408:                     unmatched = _unmatched_image_message(
409:                         message.get("group_name", ""),
410:                         [message],
411:                     )
412:                     if unmatched:
413:                         unmatched_messages.append(unmatched)
414:             else:
415:                 current_target["images"] = _dedupe_images(
416:                     current_target["images"] + message["images"]
417:                 )
418:                 current_target["image_errors"] = list(dict.fromkeys(
419:                     current_target["image_errors"] + message["image_errors"]
420:                 ))
421:         elif message.get("images") or message.get("image_errors"):
422:             # Ảnh không có target hiện tại -> thử ghép vào bài phòng ngay trước đó
423:             # (trường hợp ảnh gửi xen kẽ giữa 2 bài đăng, thuộc bài trước)
424:             if (
425:                 previous_target is not None
426:                 and not _is_different_listing_boundary(
427:                     message.get("raw_text", ""),
428:                     previous_target.get("raw_text", ""),
429:                 )
430:             ):
431:                 previous_target["images"] = _dedupe_images(
432:                     previous_target["images"] + message["images"]
433:                 )
434:                 previous_target["image_errors"] = list(dict.fromkeys(
435:                     previous_target["image_errors"] + message["image_errors"]
436:                 ))
437:             else:
438:                 unmatched = _unmatched_image_message(
439:                     message.get("group_name", ""),
440:                     [message],
441:                 )
442:                 if unmatched:
443:                     unmatched_messages.append(unmatched)
444:     return paired_messages, unmatched_messages
445: 
446: 
447: def _is_group_in_set(group_name: str, group_set: set) -> bool:
448:     norm = _normalize_group_label(group_name)
449:     for target in group_set:
450:         norm_target = _normalize_group_label(target)
451:         if norm == norm_target or norm_target in norm or norm in norm_target:
452:             return True
453:     return False
454: 
455: 
456: def _prepare_group_messages(
457:     group_name: str,
458:     messages: List[Dict[str, Any]],
459: ) -> tuple:
460:     if _is_group_in_set(group_name, PRECEDING_IMAGE_GROUPS):
461:         return _attach_preceding_images(messages)
462:     # Mọi nhóm khác mặc định dùng _attach_following_images (có hỗ trợ ghép cả trước lẫn sau)
463:     return _attach_following_images(messages)
464: 
465: 
466: def _has_multiple_listing_addresses(raw_text: str) -> bool:
467:     addresses = {
468:         " ".join(match.split()).casefold()
469:         for match in re.findall(
470:             r"(?im)^\s*.*?địa\s*chỉ\s*:\s*(.+?)\s*$",
471:             str(raw_text or "").replace("\xa0", " "),
472:         )
473:     }
474:     return len(addresses) > 1
475: 
476: 
477: def _separate_ambiguous_listing_images(
478:     group_name: str,
479:     messages: List[Dict[str, Any]],
480: ) -> List[Dict[str, Any]]:
481:     unmatched_messages = []
482:     for message in messages:
483:         if not _has_multiple_listing_addresses(message.get("raw_text", "")):
484:             continue
485:         unmatched = _unmatched_image_message(group_name, [message])
486:         if unmatched:
487:             unmatched_messages.append(unmatched)
488:         message["images"] = []
489:         message["image_errors"] = []
490:     return unmatched_messages
491: 
492: 
493: def _pair_page_images_with_messages(
494:     group_name: str,
495:     page_images: List[Dict[str, Any]],
496:     bubble_records: List[Dict[str, Any]],
497:     room_messages: List[Dict[str, Any]],
498: ) -> List[Dict[str, Any]]:
499:     norm_group = _normalize_group_label(group_name)
500:     max_bubble_gap = 2
501:     for gap_group, gap in PAGE_IMAGE_ADJACENCY_GAPS.items():
502:         norm_gap = _normalize_group_label(gap_group)
503:         if norm_gap == norm_group or norm_gap in norm_group or norm_group in norm_gap:
504:             max_bubble_gap = gap
505:             break
506:     is_preceding = _is_group_in_set(group_name, PRECEDING_IMAGE_GROUPS)
507:     is_following = not is_preceding
508:     unmatched = []
509:     room_by_index = {
510:         message.get("_bubble_index"): message
511:         for message in room_messages
512:         if message.get("_bubble_index") is not None
513:     }
514: 
515:     def target_for_bubble_index(bubble_index):
516:         record = next(
517:             (
518:                 candidate
519:                 for candidate in bubble_records
520:                 if candidate["bubble_index"] == bubble_index
521:             ),
522:             None,
523:         )
524:         if not record:
525:             return None
526:         if record.get("is_text_candidate"):
527:             return room_by_index.get(bubble_index)
528:         if is_following:
529:             previous_room_indices = [
530:                 index for index in room_by_index if index < bubble_index
531:             ]
532:             if previous_room_indices:
533:                 nearest_index = max(previous_room_indices)
534:                 if bubble_index - nearest_index <= max_bubble_gap:
535:                     target_candidate = room_by_index[nearest_index]
536:                     has_boundary = False
537:                     for b_rec in bubble_records:
538:                         r_idx = b_rec.get("bubble_index")
539:                         if r_idx is not None and nearest_index < r_idx < bubble_index:
540:                             if _is_different_listing_boundary(
541:                                 b_rec.get("raw_text", ""),
542:                                 target_candidate.get("raw_text", ""),
543:                             ):
544:                                 has_boundary = True
545:                                 break
546:                     if not has_boundary:
547:                         return target_candidate
548:         if is_preceding:
549:             next_room_indices = [
550:                 index for index in room_by_index if index > bubble_index
551:             ]
552:             if next_room_indices:
553:                 nearest_index = min(next_room_indices)
554:                 if nearest_index - bubble_index <= max_bubble_gap:
555:                     target_candidate = room_by_index[nearest_index]
556:                     has_boundary = False
557:                     for b_rec in bubble_records:
558:                         r_idx = b_rec.get("bubble_index")
559:                         if r_idx is not None and bubble_index < r_idx < nearest_index:
560:                             if _is_different_listing_boundary(
561:                                 b_rec.get("raw_text", ""),
562:                                 target_candidate.get("raw_text", ""),
563:                             ):
564:                                 has_boundary = True
565:                                 break
566:                     if not has_boundary:
567:                         return target_candidate
568:         return None
569: 
570:     for image in page_images:
571:         source_text = image.get("source_text", "")
572:         normalized_source = _normalize_message_text(source_text)
573:         target = None
574:         source_bubble_index = image.get("source_bubble_index")
575:         has_source_bubble_index = isinstance(source_bubble_index, int)
576:         if has_source_bubble_index:
577:             target = target_for_bubble_index(source_bubble_index)
578: 
579:         if target is None and not has_source_bubble_index:
580:             matching_records = [
581:                 record
582:                 for record in bubble_records
583:                 if normalized_source
584:                 and _normalize_message_text(record.get("raw_text"))
585:                 == normalized_source
586:             ]
587:             if len(matching_records) == 1:
588:                 target = target_for_bubble_index(
589:                     matching_records[0]["bubble_index"]
590:                 )
591: 
592:         if target is None and not has_source_bubble_index and normalized_source:
593:             if not _has_multiple_listing_addresses(source_text) and not _is_chat_page_transcript(source_text):
594:                 matching_rooms = [
595:                     message
596:                     for message in room_messages
597:                     if len(_normalize_message_text(message.get("raw_text"))) >= 40
598:                     and _normalize_message_text(message.get("raw_text"))
599:                     in normalized_source
600:                 ]
601:                 if len(matching_rooms) == 1:
602:                     target = matching_rooms[0]
603: 
604:         image.pop("source_bubble_index", None)
605:         if target is None:
606:             unmatched.append(image)
607:             continue
608: 
609:         image.pop("source_text", None)
610:         target["images"] = _dedupe_images(
611:             target.get("images", []) + [image]
612:         )
613: 
614:     return unmatched
615: 
616: 
617: class MessageHandlerError(RuntimeError):
618:     """Raised when processing a collected message fails."""
619: 
620: 
621: class ZaloCollector:
622:     def __init__(self, headless: bool = False):
623:         self.headless = headless
624:         SESSION_DIR.mkdir(parents=True, exist_ok=True)
625: 
626:     @staticmethod
627:     def _raise_if_profile_in_use(error: Exception) -> None:
628:         if "opening in existing browser session" in str(error).casefold():
629:             raise RuntimeError(
630:                 "Profile Zalo đang được Chrome hoặc Edge sử dụng. "
631:                 "Hãy đóng cửa sổ Zalo Web và chờ trình duyệt thoát hẳn trước khi thử lại."
632:             ) from error
633: 
634:     def _get_browser_context(self, p, headless: bool = False):
635:         """Khởi chạy trình duyệt đáng tin cậy: ưu tiên Chrome/Edge thật của máy tính để tránh bị Windows chặn."""
636:         base_args = [
637:             "--disable-blink-features=AutomationControlled",
638:             "--no-first-run",
639:             "--no-default-browser-check"
640:         ]
641:         
642:         # 1. Thử dùng Google Chrome chính thức trên máy
643:         try:
644:             return p.chromium.launch_persistent_context(
645:                 user_data_dir=str(SESSION_DIR),
646:                 channel="chrome",
647:                 headless=headless,
648:                 args=base_args
649:             )
650:         except Exception as e_chrome:
651:             self._raise_if_profile_in_use(e_chrome)
652:             _safe_print(
653:                 f"Không thể mở Chrome: {e_chrome}. Đang thử Microsoft Edge..."
654:             )
655: 
656:         # 2. Thử dùng Microsoft Edge chính thức trên máy
657:         try:
658:             return p.chromium.launch_persistent_context(
659:                 user_data_dir=str(SESSION_DIR),
660:                 channel="msedge",
661:                 headless=headless,
662:                 args=base_args
663:             )
664:         except Exception as e_edge:
665:             self._raise_if_profile_in_use(e_edge)
666:             _safe_print(
667:                 f"Không thể mở Edge: {e_edge}. Đang thử Chromium mặc định..."
668:             )
669: 
670:         # 3. Fallback dùng Chromium mặc định
671:         try:
672:             return p.chromium.launch_persistent_context(
673:                 user_data_dir=str(SESSION_DIR),
674:                 headless=headless,
675:                 args=base_args
676:             )
677:         except Exception as e_chromium:
678:             self._raise_if_profile_in_use(e_chromium)
679:             raise
680: 
681:     def launch_direct_browser(self) -> Dict[str, Any]:
682:         """Tương thích ngược; đăng nhập qua Playwright để đóng profile trước khi quét."""
683:         return self.launch_for_login()
684: 
685:     def _dismiss_popups(self, page):
686:         """Tự động đóng các popup thông báo, đồng bộ thường gặp của Zalo Web."""
687:         for text in ["Để sau", "Bỏ qua", "Đóng", "Không phải bây giờ", "Sau"]:
688:             try:
689:                 elem = page.locator(f"button:has-text('{text}'), div:has-text('{text}')").first
690:                 if elem.count() > 0 and elem.is_visible():
691:                     elem.click(timeout=1500)
692:                     time.sleep(0.5)
693:             except Exception:
694:                 pass
695: 
696:     def _save_message_images(
697:         self,
698:         request_context,
699:         bubble,
700:         group_name: str,
701:         raw_text: str,
702:         exclude_urls: Optional[set] = None,
703:         include_context: bool = False,
704:     ) -> tuple:
705:         images = []
706:         errors = []
707:         seen_urls = set()
708: 
709:         try:
710:             image_infos = bubble.evaluate(
711:                 """async (bubble) => {
712:                     const selector =
713:                         'img, [style*="background-image"], [data-src], ' +
714:                         '[data-original], [data-lazy-src], [data-image], [data-url], ' +
715:                         '[data-origin-src], [data-orig], [data-hd], source[srcset], ' +
716:                         '.photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture';
717:                     const messageSelector =
718:                         '.message-view, .chat-item, .card--text, ' +
719:                         'div[id^="msg_"], .content-bubble, .chat-message';
720:                     const messageNodes = Array.from(
721:                         document.querySelectorAll(messageSelector)
722:                     );
723:                     const elements = Array.from(
724:                         bubble.querySelectorAll(selector)
725:                     );
726:                     return Promise.all(elements.map(async (element) => {
727:                         try {
728:                             const srcset = element.getAttribute('srcset');
729:                             const srcsetUrl = srcset
730:                                 ? srcset.split(',')[0].trim().split(/\\s+/)[0]
731:                                 : null;
732:                             const rect = element.getBoundingClientRect();
733:                             let bgUrl = null;
734:                             try {
735:                                 const bg = getComputedStyle(element).backgroundImage || '';
736:                                 const match = bg.match(/url\\(["']?(.*?)["']?\\)/);
737:                                 if (match && match[1]) {
738:                                     bgUrl = match[1].replace(/&quot;/g, '').replace(/["']/g, '').trim();
739:                                 }
740:                             } catch (e) {}
741:                             const src = element.currentSrc ||
742:                                 element.getAttribute('src') ||
743:                                 element.getAttribute('data-src') ||
744:                                 element.getAttribute('data-original') ||
745:                                 element.getAttribute('data-lazy-src') ||
746:                                 element.getAttribute('data-image') ||
747:                                 element.getAttribute('data-url') ||
748:                                 element.getAttribute('data-origin-src') ||
749:                                 element.getAttribute('data-orig') ||
750:                                 element.getAttribute('data-hd') ||
751:                                 srcsetUrl ||
752:                                 bgUrl;
753:                             let sourceText = '';
754:                             let sourceBubbleIndex = -1;
755:                             let ancestor = element.parentElement;
756:                             while (ancestor && ancestor !== document.body) {
757:                                 if (ancestor.matches(messageSelector)) {
758:                                 const ancestorIndex = messageNodes.indexOf(
759:                                     ancestor
760:                                 );
761:                                 if (
762:                                     sourceBubbleIndex < 0
763:                                     && ancestorIndex >= 0
764:                                 ) {
765:                                     sourceBubbleIndex = ancestorIndex;
766:                                 }
767:                                     const text = (ancestor.innerText || '').trim();
768:                                     if (text.length >= 15) {
769:                                         sourceText = text;
770:                                     if (ancestorIndex >= 0) {
771:                                         sourceBubbleIndex = ancestorIndex;
772:                                     }
773:                                         break;
774:                                     }
775:                                 }
776:                                 ancestor = ancestor.parentElement;
777:                             }
778:                             let embeddedDataUrl = null;
779:                             if (src && src.startsWith('data:')) {
780:                                 embeddedDataUrl = src;
781:                             } else if (src && src.startsWith('blob:')) {
782:                                 const response = await fetch(src);
783:                                 if (!response.ok) {
784:                                     throw new Error(
785:                                         `Ảnh blob trả về HTTP ${response.status}.`
786:                                     );
787:                                 }
788:                                 const blob = await response.blob();
789:                                 embeddedDataUrl = await new Promise(
790:                                     (resolve, reject) => {
791:                                         const reader = new FileReader();
792:                                         reader.onload = () => resolve(reader.result);
793:                                         reader.onerror = () => reject(reader.error);
794:                                         reader.readAsDataURL(blob);
795:                                     }
796:                                 );
797:                             }
798:                             return {
799:                                 src,
800:                                 embeddedDataUrl,