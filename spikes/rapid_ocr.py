import sys, time
from PIL import Image
import numpy as np
from rapidocr import RapidOCR, LangRec, ModelType, OCRVersion
eng = RapidOCR(params={"Rec.lang_type": "de"})
img = Image.open(sys.argv[1]).convert("RGB")
img = img.resize((img.width*3, img.height*3), Image.Resampling.LANCZOS)
t=time.time(); r = eng(np.array(img)); print("sec", round(time.time()-t,2))
print("\n".join(r.txts or []))
