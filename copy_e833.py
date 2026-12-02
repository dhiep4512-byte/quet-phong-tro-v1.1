import os
import shutil

artifact_dir = r'C:\Users\Admin\.gemini\antigravity\brain\bf1734bf-bdb1-4b1b-8b74-834fc7b4d4d7'
src_dir = r'data/zalo_images'

f = 'e8333a01395ada48137183dd2165d3fdfd073cae8d7d7cdc49d5090aacf1ba05.jpg'
shutil.copy2(os.path.join(src_dir, f), os.path.join(artifact_dir, 'check_e8333a01.jpg'))
print("Copied check_e8333a01.jpg")
