import shutil
import os

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

batch_162544 = [
    'f8fbf8d95c21d9a99df5dc5dc3ac80767a1c9bd7f505566a0d72d9d0f118c109.jpg',
    '7cbce33f5c463ad411006143587a90d4563c0f78ae886f7d0454e5bc7f444439.jpg',
    '07d7525a1491f0a1df4cc9977231789eb31dd4e5d25fdca65c3d1d9419609a50.jpg',
    '60d91722d3fb11f1d1d0b766e1199168979a874dbc423b24f3a676742d8801a4.jpg',
    '7e0e48a40da6ccdf7c9938beb65eb77a38e3876f78d24ba998bb5e043c41d762.jpg',
    'f34f21abb93a6b24b4d90396f340836aad391359a6ee0c589bf59454e83d737a.jpg',
    'b0cd4e8d1b54f6c4f9319255ec08b52d5d6aeda6be58c726a51050f880e0757d.jpg',
    'c925b7e2b1282799793ecd6eb46b5cfee787d5912e73fda3905c2da3cd2c6d94.jpg',
    '28352b36d203db9d2602a119803e4442fdcbde081a5d110aee4bb8d657bb235c.jpg',
    'bc600320e9730b52e39f0fe01b53d15e9b160a54bcef71933e72e18118b40a4d.jpg',
    '26f93e641b7443378220a8c64b85ca4cc717c4d2b49d32e240b25c8cabaf4fab.jpg',
    '720ccbd8d393e72836dbdc3b45c5136aad9cf7c35223893cce660f168c92a93c.jpg'
]

for idx, fn in enumerate(batch_162544):
    src = os.path.join(src_dir, fn)
    dst = os.path.join(artifact_dir, f"b1625_{idx:02d}_{fn}")
    shutil.copy2(src, dst)
    print(f"Copied b1625_{idx:02d}_{fn}")
