import sys
sys.path.insert(0, r'C:\Users\Admin\Documents\quét phòng trọ v1.1')
from src.local_processor import is_ignorable_message

t = 'a\nBùi\xa0Thu\xa0Hằng\n00:43\n:-((\n1\n/-strong\n/-heart\n:>\n:o\n:-((\n:-h'
print(f"is_ignorable_message: {is_ignorable_message(t)}")
