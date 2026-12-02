import sys
sys.path.insert(0, r'c:\Users\Admin\Documents\quét phòng trọ v1.1')
from src.local_processor import parse_zalo_message_time

text = '00:26\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h'
print("parse_zalo_message_time:", parse_zalo_message_time(text))
