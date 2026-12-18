from io import BytesIO


def extract_barcode(image_bytes: bytes) -> str | None:
    try:
        from pyzbar.pyzbar import decode
        from PIL import Image

        matches = decode(Image.open(BytesIO(image_bytes)))
        return matches[0].data.decode("utf-8") if matches else None
    except Exception:
        return None