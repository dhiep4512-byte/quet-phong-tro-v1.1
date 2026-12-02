from src.zalo_collector import ZaloCollector

if __name__ == "__main__":
    collector = ZaloCollector(headless=True)
    collector.launch_direct_browser()
