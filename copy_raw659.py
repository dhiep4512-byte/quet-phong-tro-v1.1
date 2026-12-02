import shutil
import os

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

raw659_imgs = [
    'f151f115d9e7454f1d74f93454bb409ae543565b1bd4554391f66b431bb8b49c.jpg',
    '92e7388211c5cd616bd3b89b2409f0135568d4157272f41a4731aead378d7b6e.jpg',
    'dcd59e845005aed9e7e0996adace7cc148124b0590ff2bde77843e433ba20850.jpg',
    '302dfa2335af7e849453740d087e5d0170a3c0bd8ee8105a2b0f0b623c48679d.jpg',
    'ee4671b831127c98929103086389c785989f8a8eab0908d488b3c34dee3dcf1e.jpg',
    '9faf6c98815b75ec4030d742228c0f14aa1bf0b68f5addbf88d03973ef89d861.jpg',
    'c22968a012fdc9ca1aeb01dc4510179ac7024b4ba59fadd802ffc6ee360a1119.jpg',
    'f4c8d7e510f7874ef89bf0e55d2f3bc1c0f797ed1d075f14c560d530d64577a8.jpg',
    'fb056bd76b6c50d320869c8963ad9516903ff6ccb47c4509b2ef03b860143bf8.jpg',
    '1956f80c529cf828cc4258f794feb49865097739332c96db2becb10adc181c11.jpg',
    '156314060ef2e45a71fc77789f87def64c4490caadded99662516724738ddb20.jpg',
    'beac11a9ece500f9f9d31b4b41fdfecc9a6e9176a42f21a740135c9d047a57e0.jpg'
]

for idx, fn in enumerate(raw659_imgs):
    src = os.path.join(src_dir, fn)
    dst = os.path.join(artifact_dir, f"r659_{idx:02d}_{fn}")
    shutil.copy2(src, dst)
    print(f"Copied r659_{idx:02d}_{fn}")
