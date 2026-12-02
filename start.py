import subprocess
import sys
import os

def main():
    print("======================================================")
    print("      HE THONG TU DONG HOA PHONG TRO (ZALO -> MXH)    ")
    print("======================================================")
    print()

    # Chuyển về thư mục chứa file start.py
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    print("[1/3] Đang kiểm tra và cài đặt thư viện cần thiết...")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], check=False)

    print("\n[2/3] Đang kiểm tra trình duyệt Chromium cho Zalo...")
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)

    print("\n[3/3] Đang khởi chạy Giao diện Web...")
    print(">>> Trình duyệt sẽ mở tại địa chỉ: http://localhost:8501")
    subprocess.run([sys.executable, "-m", "streamlit", "run", "app.py"], check=False)

if __name__ == "__main__":
    main()
