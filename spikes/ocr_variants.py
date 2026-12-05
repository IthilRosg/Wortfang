import numpy as np, sys
from PIL import Image
from rapidocr import RapidOCR
ocr = RapidOCR(params={"Rec.lang_type": "de"})
img = Image.open("spikes/out/crop4.png").convert("RGB")
W,H = img.size
def run(name, im):
    r = ocr(np.array(im)); print(f"{name:28s}", [round(x,2) for x in (r.scores or [])], list(r.txts or [])[:3])
run("crop4 as saved (2x)", img)
run("half size (1x)", img.resize((W//2,H//2), Image.Resampling.LANCZOS))
run("1.5x", img.resize((int(W*.75),int(H*.75)), Image.Resampling.LANCZOS))
run("3x of 1x", img.resize((W//2*3,H//2*3), Image.Resampling.LANCZOS))
body = img.crop((0, int(H*.22), W, H))
run("body only (no name tab)", body)
# half-split of text line 1
line1 = img.crop((0, int(H*.25), W, int(H*.50)))
run("line1 strip", line1)
run("line1 left half", line1.crop((0,0,W//2+60,line1.height)))
run("line1 right half", line1.crop((W//2-60,0,W,line1.height)))
