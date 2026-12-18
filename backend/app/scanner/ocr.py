from io import BytesIO


def extract_text(image_bytes: bytes) -> tuple[str, str]:
    try:
        from paddleocr import PaddleOCR
        from PIL import Image
        import numpy as np

        result = PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False).predict(np.array(Image.open(BytesIO(image_bytes))))
        lines = []
        for page in result:
            for text in page.get("rec_texts", []):
                lines.append(str(text))
        return "\n".join(lines), "paddleocr"
    except Exception:
        pass
    try:
        import pytesseract
        from PIL import Image

        return pytesseract.image_to_string(Image.open(BytesIO(image_bytes))), "tesseract"
    except Exception:
        return "", "OCR_UNAVAILABLE"