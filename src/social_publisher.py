from pathlib import Path
import requests
from typing import Tuple, Dict, Any, List, Union

class SocialPublisher:
    def __init__(self, fb_page_id: str = "", fb_access_token: str = "", threads_user_id: str = "", threads_access_token: str = ""):
        self.fb_page_id = fb_page_id.strip() if fb_page_id else ""
        self.fb_access_token = fb_access_token.strip() if fb_access_token else ""
        self.threads_user_id = threads_user_id.strip() if threads_user_id else ""
        self.threads_access_token = threads_access_token.strip() if threads_access_token else ""

    def post_facebook(
        self,
        caption: str,
        images: List[Union[str, Dict[str, str]]] = None
    ) -> Tuple[bool, str, str]:
        """
        Đăng bài lên Facebook Fanpage qua Meta Graph API.
        Trả về: (thành công: bool, post_id: str, thông báo: str)
        """
        if not self.fb_page_id or not self.fb_access_token:
            return False, "", "Chưa cấu hình Facebook Page ID hoặc Page Access Token."

        # Trường hợp 1: Tải ảnh đã lưu cục bộ lên Facebook.
        if images:
            image = images[0]
            image_url = image.get("url", "") if isinstance(image, dict) else image
            image_path_value = image.get("path", "") if isinstance(image, dict) else ""
            image_path = Path(image_path_value) if image_path_value else None
            if image_path and not image_path.is_absolute():
                image_path = Path(__file__).resolve().parent.parent / image_path

            try:
                url = f"https://graph.facebook.com/v19.0/{self.fb_page_id}/photos"
                payload = {"caption": caption, "access_token": self.fb_access_token}
                if image_path and image_path.is_file():
                    with image_path.open("rb") as image_file:
                        resp = requests.post(
                            url,
                            data=payload,
                            files={"source": image_file},
                            timeout=30,
                        )
                elif image_url and image_url.startswith("http"):
                    resp = requests.post(
                        url,
                        data={**payload, "url": image_url},
                        timeout=30,
                    )
                else:
                    resp = None

                if resp is not None:
                    data = resp.json()
                    if "id" in data:
                        post_id = data.get("post_id", data["id"])
                        return True, post_id, f"Đăng Facebook thành công (Photo ID: {post_id})"
                    error_msg = data.get("error", {}).get("message", str(data))
                    return False, "", f"Lỗi Facebook API: {error_msg}"
            except Exception as e:
                return False, "", f"Lỗi kết nối Facebook: {str(e)}"

        # Trường hợp 2: Đăng bài dạng Status/Feed thông thường
        url = f"https://graph.facebook.com/v19.0/{self.fb_page_id}/feed"
        payload = {
            "message": caption,
            "access_token": self.fb_access_token
        }
        
        try:
            resp = requests.post(url, data=payload, timeout=30)
            data = resp.json()
            if "id" in data:
                return True, data["id"], f"Đăng Facebook thành công (Post ID: {data['id']})"
            else:
                error_msg = data.get("error", {}).get("message", str(data))
                return False, "", f"Lỗi Facebook API: {error_msg}"
        except Exception as e:
            return False, "", f"Lỗi kết nối Facebook: {str(e)}"

    def post_threads(
        self,
        caption: str,
        image_url: Union[str, Dict[str, str]] = None
    ) -> Tuple[bool, str, str]:
        """
        Đăng bài lên Threads qua Threads Graph API chính thức.
        Quy trình: Bước 1 tạo container -> Bước 2 publish container.
        Trả về: (thành công: bool, post_id: str, thông báo: str)
        """
        if not self.threads_user_id or not self.threads_access_token:
            return False, "", "Chưa cấu hình Threads User ID hoặc Threads Access Token."

        # Bước 1: Tạo media container
        create_url = f"https://graph.threads.net/v1.0/{self.threads_user_id}/threads"
        payload = {
            "access_token": self.threads_access_token,
            "text": caption
        }
        if isinstance(image_url, dict):
            image_url = image_url.get("url", "")
        if image_url and image_url.startswith("http"):
            payload["media_type"] = "IMAGE"
            payload["image_url"] = image_url
        else:
            payload["media_type"] = "TEXT"

        try:
            res_create = requests.post(create_url, data=payload, timeout=30)
            data_create = res_create.json()
            
            if "id" not in data_create:
                err_msg = data_create.get("error", {}).get("message", str(data_create))
                return False, "", f"Lỗi tạo Threads Container: {err_msg}"
                
            creation_id = data_create["id"]

            # Bước 2: Publish container
            publish_url = f"https://graph.threads.net/v1.0/{self.threads_user_id}/threads_publish"
            pub_payload = {
                "creation_id": creation_id,
                "access_token": self.threads_access_token
            }
            res_pub = requests.post(publish_url, data=pub_payload, timeout=30)
            data_pub = res_pub.json()
            
            if "id" in data_pub:
                return True, data_pub["id"], f"Đăng Threads thành công (Post ID: {data_pub['id']})"
            else:
                err_msg = data_pub.get("error", {}).get("message", str(data_pub))
                return False, "", f"Lỗi Publish Threads: {err_msg}"

        except Exception as e:
            return False, "", f"Lỗi kết nối Threads: {str(e)}"
