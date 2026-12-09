"""UOS Library AI - book_scanner.py

Hybrid Book Scanner engine (Phase 2). Works on image BYTES from
the camera or an upload; images are processed in memory only and
never stored.

Priority order (per the approved specification):
  1. Barcode decode (zxing-cpp) -> exact Barcode search in the
     official catalogue (catalogue_data.search_barcode). Values
     stay TEXT - leading zeros and letters are preserved, and
     duplicate barcodes return ALL matching records.
  2. If no barcode matches: OCR of the cover (Tesseract via
     pytesseract, English + Urdu when the language data is
     installed) -> ISBN extraction -> exact ISBN search; then
     title/author candidate search. OCR results are ALWAYS
     presented as possible matches, never as certain facts.
  3. If nothing is found: the caller shows the 'could not
     confidently identify' message and manual title/author
     search (which uses the same catalogue functions).

Fail-safe by design: if zxing-cpp or Tesseract is unavailable,
the affected step reports itself unavailable and the rest of the
application is untouched. No availability status is ever
inferred - the catalogue dataset contains none.
"""
import io
import re

import catalogue_data

MAX_IMAGE_BYTES = 10 * 1024 * 1024      # 10 MB upload cap
MAX_EDGE = 2000                          # resize long edge for OCR

_ISBN_RE = re.compile(r"(97[89][-\s]?)?\d[-\s]?\d{3,5}[-\s]?\d{3,5}"
                      r"[-\s]?[\dXx]")


def _zxing():
    try:
        import zxingcpp
        return zxingcpp
    except Exception:
        return None


def barcode_available():
    return _zxing() is not None


def _tesseract_langs():
    """Installed Tesseract languages, or None if the Tesseract
    program itself is unavailable."""
    try:
        import shutil
        if not shutil.which("tesseract"):
            return None
        import pytesseract
        return pytesseract.get_languages(config="")
    except Exception:
        return None


def ocr_available():
    return _tesseract_langs() is not None


def load_image(image_bytes):
    """Validate + open an image. Returns a PIL Image (converted,
    size-capped) or None for invalid/oversized/corrupt input."""
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        return None
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes))
        img.verify()
        img = Image.open(io.BytesIO(image_bytes))
        img = img.convert("RGB")
        if max(img.size) > MAX_EDGE:
            img.thumbnail((MAX_EDGE, MAX_EDGE))
        return img
    except Exception:
        return None


def decode_barcodes(img):
    """All barcodes in the image: [{'text':..., 'format':...}].
    Values are returned exactly as decoded (TEXT)."""
    zx = _zxing()
    if zx is None or img is None:
        return []
    try:
        results = zx.read_barcodes(img, try_rotate=True,
                                   try_invert=True, try_downscale=True)
    except Exception:
        return []
    out = []
    for r in results:
        text = (r.text or "").strip()
        if text and not any(d["text"] == text for d in out):
            out.append({"text": text,
                        "format": str(getattr(r, "format", ""))})
    return out


def ocr_image(img):
    """OCR text of a cover image (English + Urdu when the Urdu
    language data is installed). '' when OCR is unavailable."""
    langs = _tesseract_langs()
    if langs is None or img is None:
        return ""
    import pytesseract
    use = [l for l in ("eng", "urd") if l in langs]
    if not use:
        return ""
    try:
        return pytesseract.image_to_string(img, lang="+".join(use))
    except Exception:
        return ""


def extract_isbns(text):
    found = []
    for m in _ISBN_RE.finditer(text or ""):
        digits = "".join(ch for ch in m.group(0) if ch.isalnum())
        if len(digits) in (10, 13) and digits not in found:
            found.append(digits)
    return found


def cover_candidates(ocr_text, limit=5):
    """Possible catalogue matches from OCR text. Each candidate is
    a record dict with a '_signal' note (exact title / title line /
    author line). Deliberately conservative: single common words
    never produce a candidate."""
    lines = [" ".join(l.split()) for l in (ocr_text or "").splitlines()]
    lines = [l for l in lines if len(l) >= 4]
    cands, seen = [], set()

    def add(rows, signal):
        for rec in rows:
            if rec["row_id"] not in seen and len(cands) < limit:
                seen.add(rec["row_id"])
                rec = dict(rec)
                rec["_signal"] = signal
                cands.append(rec)

    # Whole-line exact title matches first (strongest signal).
    for line in lines:
        rows, total = catalogue_data.search_title(line)
        exact = [r for r in rows
                 if catalogue_data._norm(r.get("title")) ==
                 catalogue_data._norm(line)]
        if exact:
            add(exact, "exact title match")
    # Line-by-line title search (needs a distinctive line: at
    # least 2 words or 8+ characters, and a modest result count).
    for line in lines:
        if len(line.split()) < 2 and len(line) < 8:
            continue
        rows, total = catalogue_data.search_title(line)
        if 0 < total <= 8:
            add(rows, "title text match")
    # Author search on lines.
    for line in lines:
        if len(line.split()) < 2:
            continue
        rows, total = catalogue_data.search_author(line)
        if 0 < total <= 8:
            add(rows, "author text match")
    return cands


def scan_image(image_bytes):
    """Full scan pipeline. Returns a dict:
    {status, barcodes, barcode_records, isbn_records,
     ocr_text, candidates, error}
    status: 'invalid' | 'barcode' | 'isbn' | 'cover' | 'unknown'
    """
    result = {"status": "unknown", "barcodes": [],
              "barcode_records": [], "isbn_records": [],
              "ocr_text": "", "candidates": [], "error": None}
    img = load_image(image_bytes)
    if img is None:
        result["status"] = "invalid"
        result["error"] = ("The image could not be read. Please "
                           "use a clear JPG, PNG or WEBP image "
                           "(maximum 10 MB).")
        return result
    # 1. Barcode first.
    codes = decode_barcodes(img)
    result["barcodes"] = codes
    for code in codes:
        recs = catalogue_data.search_barcode(code["text"])
        if recs:
            result["barcode_records"] = recs
            result["status"] = "barcode"
            return result
    # 2. Cover OCR -> ISBN, then title/author candidates.
    text = ocr_image(img)
    result["ocr_text"] = text
    for isbn in extract_isbns(text):
        recs = catalogue_data.search_isbn(isbn)
        if recs:
            result["isbn_records"] = recs
            result["status"] = "isbn"
            return result
    result["candidates"] = cover_candidates(text)
    if result["candidates"]:
        result["status"] = "cover"
    return result
