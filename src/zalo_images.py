import base64
import hashlib
import time
from pathlib import Path
from typing import List, Dict, Any, Optional
from urllib.parse import unquote_to_bytes

import src.zalo_collector as zalo_collector
from src.zalo_pairing import (
    MAX_IMAGE_SIZE_BYTES,
    MIN_PHOTO_DIMENSION,
    is_ignored_image_url,
    _safe_print,
)

def _detect_image_extension(image_bytes: bytes) -> Optional[str]:
    """Sniff image file extension from magic bytes when MIME type is generic."""
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return ".webp"
    if image_bytes.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if image_bytes.startswith(b"BM"):
        return ".bmp"
    return None


def _save_message_images(
    request_context,
    bubble,
    group_name: str,
    raw_text: str = "",
    exclude_urls: Optional[set] = None,
    include_context: bool = False,
) -> tuple:
    images = []
    errors = []
    seen_urls = set()

    try:
        image_infos = bubble.evaluate(
            """async (bubble) => {
                const selector =
                    'img, [style*="background-image"], [data-src], ' +
                    '[data-original], [data-lazy-src], [data-image], [data-url], ' +
                    '[data-origin-src], [data-orig], [data-hd], [data-download-url], source[srcset], ' +
                    '.album__item, [data-component="photo"], .photo-item, .chat-image, .picture-item, .card-image, .image-item, div.picture';
                const messageSelector =
                    '.message-view, .chat-item, .card--text, ' +
                    'div[id^="msg_"], div[id^="bb_msg_id_"], .content-bubble, .chat-message';
                const rawNodes = Array.from(
                    document.querySelectorAll(messageSelector)
                );
                const rawSkip = rawNodes.map((node) => {
                    if (node.classList && node.classList.contains('message-view')) {
                        if (node.querySelector('.chat-item, div[id^="msg_"], div[id^="bb_msg_id_"], .chat-message, .card--text, .content-bubble')) {
                            return true;
                        }
                    }
                    const canonicalMsgs = node.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"]');
                    if (canonicalMsgs.length > 1) return true;
                    const chatMsgs = node.querySelectorAll('.chat-message[data-component="bubble-message"], .chat-message');
                    if (canonicalMsgs.length === 0 && chatMsgs.length > 1) return true;
                    const selfHasMsgId = !!(node.id && (node.id.startsWith('bb_msg_id_') || node.id.startsWith('msg_')));
                    if (!selfHasMsgId && node.classList && node.classList.contains('chat-item')) {
                        const childNodes = Array.from(node.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message'));
                        if (childNodes.some(cn => cn !== node && rawNodes.includes(cn))) return true;
                    }
                    return false;
                });
                const keptSet = new Set();
                rawNodes.forEach((node, i) => { if (!rawSkip[i]) keptSet.add(node); });
                const messageNodes = rawNodes.filter((node, i) => {
                    if (rawSkip[i]) return false;
                    let p = node.parentElement;
                    while (p && p !== document.body) {
                        if (keptSet.has(p)) return false;
                        p = p.parentElement;
                    }
                    return true;
                });
                const messageNodeSet = new Set(messageNodes);

                const overallDeadline = Date.now() + (includeContext ? 12000 : 7500);
                const isPlaceholderUrl = (u) => !u || u.startsWith('data:image/svg') || u.includes('R0lGODlhAQAB');
                const isOutsideViewport = (el) => {
                    const r = el.getBoundingClientRect();
                    return r.width === 0 || r.height === 0 || r.bottom < 0 || r.top > (window.innerHeight || 900);
                };
                const captureBlobDataUrl = async (blobUrl, imgEl) => {
                    const fetchOnce = async () => {
                        const fetchPromise = fetch(blobUrl);
                        const timeoutPromise = new Promise((_, reject) =>
                            setTimeout(() => reject(new Error('Tải ảnh blob quá thời gian (timeout)')), 2500)
                        );
                        const response = await Promise.race([fetchPromise, timeoutPromise]);
                        if (!response.ok) {
                            throw new Error(`Ảnh blob trả về HTTP ${response.status}.`);
                        }
                        const blob = await response.blob();
                        return await new Promise((resolve, reject) => {
                            const reader = new FileReader();
                            reader.onload = () => resolve(reader.result);
                            reader.onerror = () => reject(reader.error);
                            reader.readAsDataURL(blob);
                        });
                    };
                    try {
                        return await fetchOnce();
                    } catch (firstErr) {
                        if (Date.now() < overallDeadline) {
                            await new Promise((resolve) => setTimeout(resolve, 150));
                            try {
                                return await fetchOnce();
                            } catch (secondErr) {
                                if (imgEl && imgEl.tagName === 'IMG' && imgEl.complete && imgEl.naturalWidth > 0) {
                                    const canvas = document.createElement('canvas');
                                    canvas.width = imgEl.naturalWidth;
                                    canvas.height = imgEl.naturalHeight;
                                    const ctx = canvas.getContext('2d');
                                    if (ctx) {
                                        ctx.drawImage(imgEl, 0, 0);
                                        return canvas.toDataURL('image/jpeg', 0.92);
                                    }
                                }
                                throw secondErr;
                            }
                        }
                        throw firstErr;
                    }
                };

                // Zalo Web dùng IntersectionObserver với div[data-anchor-id] bên trong .album__item:
                // khi ô chưa lọt vào viewport thì thẻ <img> chưa được gắn vào DOM (và có thể bị thu hồi khi cuộn qua ô khác)
                const capturedTileData = new Map();
                const isInsideQuote = (el) => !!(el && el.closest && el.closest('[class*="quote"], .quote-banner, .quote-content, [data-component*="quote"]'));
                const lazyTiles = Array.from(
                    bubble.querySelectorAll('.album__item, [data-component="photo"], .photo-item, .picture-item, div.picture')
                ).filter((tile) => {
                    if (isInsideQuote(tile)) return false;
                    if (tile.querySelector('.recalled-bg-color, [data-translate-inner="STR_RECALLED"]')) return false;
                    return !tile.querySelector('img');
                });
                if (lazyTiles.length > 0) {
                    for (const tile of lazyTiles) {
                        if (Date.now() >= overallDeadline) break;
                        try {
                            tile.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                        } catch (e) {}
                        const tileDeadline = Math.min(overallDeadline, Date.now() + 150);
                        while (Date.now() < tileDeadline) {
                            const mountedImg = tile.querySelector('img');
                            if (mountedImg) {
                                const ms = (mountedImg.currentSrc || mountedImg.getAttribute('src') || '').trim();
                                if (!isPlaceholderUrl(ms) && mountedImg.complete && mountedImg.naturalWidth > 0) {
                                    break;
                                }
                            }
                            await new Promise((resolve) => setTimeout(resolve, 40));
                        }
                    }
                    const mountDeadline = Math.min(overallDeadline, Date.now() + Math.min(3500, 600 + lazyTiles.length * 250));
                    while (Date.now() < mountDeadline) {
                        const allReady = lazyTiles.every((tile) => {
                            const img = tile.querySelector('img');
                            if (!img) return false;
                            const ms = (img.currentSrc || img.getAttribute('src') || '').trim();
                            return !isPlaceholderUrl(ms) && img.complete && img.naturalWidth > 0;
                        });
                        if (allReady) break;
                        await new Promise((resolve) => setTimeout(resolve, 70));
                    }
                    await Promise.all(lazyTiles.map(async (tile) => {
                        const mountedImg = tile.querySelector('img');
                        if (!mountedImg) return;
                        const ms = (mountedImg.currentSrc || mountedImg.getAttribute('src') || '').trim();
                        if (ms && (ms.startsWith('data:') || ms.startsWith('blob:'))) {
                            try {
                                const dataUrl = ms.startsWith('data:') ? ms : await captureBlobDataUrl(ms, mountedImg);
                                const mRect = mountedImg.getBoundingClientRect();
                                capturedTileData.set(mountedImg, {
                                    src: ms,
                                    embeddedDataUrl: dataUrl,
                                    width: mountedImg.naturalWidth || mountedImg.width || mRect.width || 0,
                                    height: mountedImg.naturalHeight || mountedImg.height || mRect.height || 0,
                                });
                            } catch (e) {}
                        }
                    }));
                }

                // Re-query sau khi các ô album đã mount xong thẻ <img> (bỏ qua ảnh nằm trong khung quote)
                let elements = Array.from(
                    bubble.querySelectorAll(selector)
                ).filter((el) => !isInsideQuote(el));
                const needsLazyWait = Date.now() < overallDeadline && elements.some((el) => {
                    if (el.tagName !== 'IMG' || capturedTileData.has(el)) return false;
                    const u = (el.currentSrc || el.getAttribute('src') || '').trim();
                    const hasFallback = !!(
                        el.getAttribute('data-src') ||
                        el.getAttribute('data-original') ||
                        el.getAttribute('data-lazy-src') ||
                        el.getAttribute('data-origin-src') ||
                        el.getAttribute('data-hd')
                    );
                    return !hasFallback && (isPlaceholderUrl(u) || !el.complete || el.naturalWidth === 0);
                });

                // Chỉ cuộn và chờ khi thực sự có thẻ <img> chưa nạp xong
                if (needsLazyWait) {
                    for (const el of elements) {
                        if (el.tagName === 'IMG' && !capturedTileData.has(el) && isOutsideViewport(el)) {
                            try {
                                el.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                            } catch (e) {}
                        }
                    }
                    const deadline = Math.min(overallDeadline, Date.now() + (elements.length > 2 ? 1800 : 1000));
                    while (Date.now() < deadline) {
                        const allReady = elements.every((el) => {
                            if (el.tagName !== 'IMG' || capturedTileData.has(el)) return true;
                            const u = (el.currentSrc || el.getAttribute('src') || '').trim();
                            return !isPlaceholderUrl(u) && el.complete && el.naturalWidth > 0;
                        });
                        if (allReady) break;
                        await new Promise((resolve) => setTimeout(resolve, 60));
                    }
                    elements = Array.from(
                        bubble.querySelectorAll(selector)
                    ).filter((el) => !isInsideQuote(el));
                }

                return Promise.all(elements.map(async (element) => {
                    try {
                        const srcset = element.getAttribute('srcset');
                        const srcsetUrl = srcset
                            ? srcset.split(',')[0].trim().split(/\\s+/)[0]
                            : null;
                        const rect = element.getBoundingClientRect();
                        let bgUrl = null;
                        try {
                            const bg = getComputedStyle(element).backgroundImage || '';
                            const match = bg.match(/url\\(["']?(.*?)["']?\\)/);
                            if (match && match[1]) {
                                bgUrl = match[1].replace(/&quot;/g, '').replace(/["']/g, '').trim();
                            }
                        } catch (e) {}
                        let rawSrc = (element.currentSrc || element.getAttribute('src') || '').trim();
                        let isPlaceholder = isPlaceholderUrl(rawSrc);
                        const explicitAttrSrc = element.getAttribute('data-src') ||
                            element.getAttribute('data-original') ||
                            element.getAttribute('data-lazy-src') ||
                            element.getAttribute('data-image') ||
                            element.getAttribute('data-url') ||
                            element.getAttribute('data-origin-src') ||
                            element.getAttribute('data-orig') ||
                            element.getAttribute('data-hd') ||
                            element.getAttribute('data-download-url') ||
                            srcsetUrl;
                        const dataSrc = explicitAttrSrc || bgUrl;
                        const preCaptured = capturedTileData.get(element);
                        if (element.tagName === 'IMG' && !preCaptured && isPlaceholder && !dataSrc && Date.now() < overallDeadline) {
                            if (isOutsideViewport(element)) {
                                try {
                                    element.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                                } catch (e) {}
                            }
                            const imgDeadline = Math.min(overallDeadline, Date.now() + 500);
                            while (Date.now() < imgDeadline) {
                                rawSrc = (element.currentSrc || element.getAttribute('src') || '').trim();
                                isPlaceholder = isPlaceholderUrl(rawSrc);
                                if (!isPlaceholder && element.complete && element.naturalWidth > 0) break;
                                await new Promise((resolve) => setTimeout(resolve, 75));
                            }
                        }
                        const src = (preCaptured && preCaptured.src) || (!isPlaceholder ? rawSrc : '') || dataSrc || rawSrc;
                        let sourceText = '';
                        let sourceBubbleIndex = -1;
                        let sourceBubbleKey = '';
                        let ancestor = element.parentElement;
                        while (ancestor && ancestor !== document.body) {
                            if (messageNodeSet.has(ancestor)) {
                                const ancestorIndex = messageNodes.indexOf(ancestor);
                                if (sourceBubbleIndex < 0 && ancestorIndex >= 0) {
                                    sourceBubbleIndex = ancestorIndex;
                                }
                                if (!sourceBubbleKey) {
                                    const qidChild = ancestor.querySelector('[data-qid]');
                                    const rawDid = ancestor.getAttribute('data-id') || '';
                                    const validDid = (rawDid && !rawDid.startsWith('div_')) ? rawDid : '';
                                    const bbChild = ancestor.querySelector('[id^="bb_msg_id_"], [id^="msg_"]');
                                    const frameChild = ancestor.querySelector('[id^="message-frame_"]');
                                    const bbAnc = (!ancestor.id && !bbChild) ? ancestor.closest('[id^="bb_msg_id_"], [id^="msg_"]') : null;
                                    const validBbAnc = (bbAnc && bbAnc.querySelectorAll('div[id^="bb_msg_id_"], div[id^="msg_"], .chat-message').length <= 1) ? bbAnc : null;
                                    sourceBubbleKey =
                                        ancestor.id ||
                                        (bbChild ? bbChild.id : '') ||
                                        (validBbAnc ? validBbAnc.id : '') ||
                                        ancestor.getAttribute('data-qid') ||
                                        (qidChild ? qidChild.getAttribute('data-qid') : '') ||
                                        (frameChild ? frameChild.id : '') ||
                                        validDid ||
                                        ancestor.getAttribute('data-zalo-scan-uid') ||
                                        '';
                                }
                                const text = (ancestor.innerText || '').trim();
                                if (text && !sourceText) {
                                    sourceText = text;
                                }
                                break;
                            }
                            ancestor = ancestor.parentElement;
                        }
                        let embeddedDataUrl = (preCaptured && preCaptured.embeddedDataUrl) || null;
                        if (!embeddedDataUrl && src && src.startsWith('data:')) {
                            embeddedDataUrl = src;
                        } else if (!embeddedDataUrl && src && src.startsWith('blob:')) {
                            if (element.tagName === 'IMG' && (!element.complete || element.naturalWidth === 0) && Date.now() < overallDeadline) {
                                const blobWaitDeadline = Math.min(overallDeadline, Date.now() + 700);
                                while (Date.now() < blobWaitDeadline) {
                                    if (element.complete && element.naturalWidth > 0) break;
                                    await new Promise((resolve) => setTimeout(resolve, 60));
                                }
                            }
                            embeddedDataUrl = await captureBlobDataUrl(src, element);
                        }
                        return {
                            src,
                            embeddedDataUrl,
                            hasExplicitDataSrc: !!explicitAttrSrc,
                            width: (preCaptured && preCaptured.width) || element.naturalWidth || element.width ||
                                rect.width || 0,
                            height: (preCaptured && preCaptured.height) || element.naturalHeight || element.height ||
                                rect.height || 0,
                            sourceText,
                            sourceBubbleIndex,
                            sourceBubbleKey
                        };
                    } catch (error) {
                        return { error: error.message || String(error) };
                    }
                }));
            }"""
        )
    except Exception as error:
        return images, [f"Không thể đọc ảnh trong vùng tin: {error}"]

    for image_index, image_info in enumerate(image_infos):
        try:
            if isinstance(image_info, dict) and image_info.get("error"):
                errors.append(
                    f"Không thể tải/lưu một ảnh: {image_info['error']}"
                )
                continue
            if isinstance(image_info, dict):
                src = image_info.get("src")
                width = image_info.get("width", 0)
                height = image_info.get("height", 0)
                embedded_data_url = image_info.get("embeddedDataUrl")
                has_explicit_data_src = bool(image_info.get("hasExplicitDataSrc"))
            else:
                src = image_info
                width = 0
                height = 0
                embedded_data_url = None
                has_explicit_data_src = False
            is_embedded = bool(
                src and src.startswith(("data:", "blob:"))
            )
            if not is_embedded and (
                ((not width and not height) and not has_explicit_data_src)
                or (width and width < MIN_PHOTO_DIMENSION)
                or (height and height < MIN_PHOTO_DIMENSION)
            ):
                continue
            elif is_embedded and (
                (width and width < MIN_PHOTO_DIMENSION)
                or (height and height < MIN_PHOTO_DIMENSION)
            ):
                continue
            if (
                not src
                or src in seen_urls
                or src in (exclude_urls or set())
                or (is_ignored_image_url(src) and not is_embedded)
            ):
                continue
            seen_urls.add(src)

            image_data = {
                "url": "" if is_embedded else src,
                "path": "",
            }
            if include_context and isinstance(image_info, dict):
                image_data["source_text"] = image_info.get("sourceText", "")
                source_bubble_index = image_info.get("sourceBubbleIndex")
                if (
                    isinstance(source_bubble_index, int)
                    and source_bubble_index >= 0
                ):
                    image_data["source_bubble_index"] = (
                        source_bubble_index
                    )
                source_bubble_key = image_info.get("sourceBubbleKey")
                image_data["source_bubble_key"] = (
                    str(source_bubble_key) if source_bubble_key else ""
                )
            # Đặt target_image_dir trước (cần cho cả embedded lẫn remote)
            target_image_dir = zalo_collector.IMAGE_DIR
            if is_embedded:
                image_data["source_url"] = src
                if not embedded_data_url or "," not in embedded_data_url:
                    errors.append("Không đọc được dữ liệu ảnh nhúng trong Zalo.")
                    continue
                header, encoded_data = embedded_data_url.split(",", 1)
                content_type = header[5:].split(";", 1)[0].strip().lower()
                try:
                    if ";base64" in header.casefold():
                        image_bytes = base64.b64decode(
                            encoded_data, validate=True
                        )
                    else:
                        image_bytes = unquote_to_bytes(encoded_data)
                except (ValueError, base64.binascii.Error) as error:
                    errors.append(f"Dữ liệu ảnh nhúng không hợp lệ: {error}")
                    continue
                filename_stem = hashlib.sha256(image_bytes).hexdigest()
            else:
                target_image_dir = zalo_collector.IMAGE_DIR
                identity = f"{group_name}\0{raw_text}\0{image_index}\0{src}"
                filename_stem = hashlib.sha256(
                    identity.encode("utf-8")
                ).hexdigest()
                existing_path = next(
                    (
                        target_image_dir / f"{filename_stem}{extension}"
                        for extension in (
                            ".jpg", ".png", ".webp", ".gif", ".bmp"
                        )
                        if (target_image_dir / f"{filename_stem}{extension}").is_file()
                    ),
                    None,
                )
                if existing_path:
                    image_data["path"] = existing_path.relative_to(
                        target_image_dir.parent.parent
                    ).as_posix()
                    images.append(image_data)
                    continue

                response = None
                last_req_err = None
                for _attempt in range(3):
                    try:
                        response = request_context.get(src, timeout=8000)
                        if response.ok or response.status < 500:
                            break
                    except Exception as req_err:
                        last_req_err = req_err
                    if _attempt < 2:
                        time.sleep(0.35 * (_attempt + 1))

                if response is None:
                    errors.append(f"Không thể tải ảnh: {last_req_err}")
                    continue

                if not response.ok:
                    errors.append(f"Ảnh trả về HTTP {response.status}.")
                    continue

                content_type = response.headers.get(
                    "content-type", ""
                ).split(";")[0].strip().lower()
                if not content_type.startswith("image/"):
                    errors.append(
                        "Liên kết trong tin nhắn không trả về dữ liệu ảnh."
                    )
                    continue

                content_length = response.headers.get("content-length")
                if (
                    content_length
                    and int(content_length) > MAX_IMAGE_SIZE_BYTES
                ):
                    errors.append("Ảnh vượt quá giới hạn lưu 20 MB.")
                    continue

                image_bytes = response.body()

            if not image_bytes:
                errors.append("Ảnh tải về không có dữ liệu.")
                continue
            if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
                errors.append("Ảnh vượt quá giới hạn lưu 20 MB.")
                continue

            if content_type == "image/jpg":
                content_type = "image/jpeg"

            extensions = {
                "image/jpeg": ".jpg",
                "image/png": ".png",
                "image/webp": ".webp",
                "image/gif": ".gif",
                "image/bmp": ".bmp",
            }
            extension = extensions.get(content_type)
            if not extension and content_type in (
                "",
                "application/octet-stream",
                "binary/octet-stream",
            ):
                extension = _detect_image_extension(image_bytes)
            if not extension:
                errors.append(f"Định dạng ảnh không hỗ trợ: {content_type}.")
                if not is_embedded:
                    images.append(image_data)
                continue

            if is_embedded:
                existing_path = target_image_dir / f"{filename_stem}{extension}"
                if existing_path.is_file():
                    image_data["path"] = existing_path.relative_to(
                        target_image_dir.parent.parent
                    ).as_posix()
                    images.append(image_data)
                    continue

            image_path = target_image_dir / f"{filename_stem}{extension}"
            target_image_dir.mkdir(parents=True, exist_ok=True)
            if not image_path.exists():
                image_path.write_bytes(image_bytes)
            image_data["path"] = image_path.relative_to(target_image_dir.parent.parent).as_posix()
            images.append(image_data)
        except Exception as error:
            errors.append(f"Không thể tải/lưu một ảnh: {error}")

    return images, errors
