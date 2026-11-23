"""Render each diagram HTML to a PNG (Edge headless, 2x scale). Usage: python render.py [name ...]"""
import os, re, subprocess, sys
from PIL import Image

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
HERE = os.path.dirname(os.path.abspath(__file__))

names = sys.argv[1:] or sorted(f[:-5] for f in os.listdir(HERE) if f.endswith(".html"))
for n in names:
    html = os.path.join(HERE, n + ".html")
    w, h = map(int, re.search(r'<svg width="(\d+)" height="(\d+)"', open(html, encoding="utf-8").read()).groups())
    png = os.path.join(HERE, n + ".png")
    subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                    f"--window-size={w},{h}", f"--screenshot={png}", "file:///" + html.replace("\\", "/")],
                   check=True, capture_output=True)
    im = Image.open(png)
    print(n, im.size)
