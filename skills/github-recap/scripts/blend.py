"""Average motion-blur sub-frames: f00042_0.png .. f00042_4.png become f00042.png.
Usage: python blend.py <frames folder>   (called by record.mjs)
"""
import sys, os, re, numpy as np
from collections import defaultdict
from PIL import Image

folder = sys.argv[1]
groups = defaultdict(list)
for name in os.listdir(folder):
    m = re.fullmatch(r'(f\d+)_\d+\.png', name)
    if m:
        groups[m.group(1)].append(name)
for base, names in groups.items():
    acc = None
    for name in names:
        img = np.asarray(Image.open(os.path.join(folder, name)).convert('RGB'), dtype=np.float32)
        acc = img if acc is None else acc + img
        os.remove(os.path.join(folder, name))
    Image.fromarray(np.clip(acc / len(names) + 0.5, 0, 255).astype(np.uint8)).save(os.path.join(folder, base + '.png'), compress_level=1)
print(f'blended {len(groups)} frames')
