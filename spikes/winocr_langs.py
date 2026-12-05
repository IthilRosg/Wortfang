from winrt.windows.media.ocr import OcrEngine
from winrt.windows.globalization import Language
print("available:", [l.language_tag for l in OcrEngine.available_recognizer_languages])
print("de-DE supported:", OcrEngine.is_language_supported(Language("de-DE")))
