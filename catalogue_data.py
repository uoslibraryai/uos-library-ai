"""UOS Library AI - catalogue_data.py

Search and display for the OFFICIAL Wazir Agha Library catalogue
records provided by the library as an Excel dataset
(CHatbot_data_newly_updated.xlsx, 4,167 records) and imported into
the separate database file `library_catalogue.db` by a one-time
import script. This module never touches the demo catalogue
(`library.db`, 80 sample books) - the two sources stay separate
and are labelled differently in every answer.

Searches:
  * Barcode - exact TEXT match (leading zeros and letters kept).
    Duplicate barcodes return ALL matching records, never one
    silently chosen record.
  * Title - full or partial, case-insensitive for English,
    Urdu script preserved.
  * Author - full or partial, case-insensitive for English,
    Urdu names preserved.

The dataset contains NO circulation status, so no answer from
this module ever claims a book is available or issued.
Every function fails safe (empty result) if the database file is
missing or unreadable - the chatbot then falls back to its normal
routes instead of showing an error.
"""
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "library_catalogue.db")

SOURCE_LABEL = "Wazir Agha Library Catalogue – Provided Dataset"
AVAILABILITY_NOTE = ("Current availability status is not included "
                     "in the provided catalogue dataset. Please "
                     "confirm availability with the library.")
AVAILABILITY_NOTE_RU = ("Is catalogue dataset mein current "
                        "availability status shamil nahi hai. "
                        "Availability ke liye library se confirm "
                        "karein.")

# (column, display label) in display order - only fields that
# contain actual data are shown.
FIELDS = [
    ("barcode", "Barcode"),
    ("accession_number", "Accession Number"),
    ("title", "Book Title"),
    ("subtitle", "Sub-Title"),
    ("author", "Author"),
    ("statement_of_responsibility", "Statement of Responsibility"),
    ("isbn", "ISBN"),
    ("edition", "Edition"),
    ("place_of_publication", "Place of Publication"),
    ("publisher", "Publisher"),
    ("year_of_publication", "Publication Year"),
    ("pages", "Pages"),
    ("other_physical_description", "Other Physical Description"),
    ("dimensions", "Dimensions"),
    ("language_of_work", "Language of Work"),
    ("subject_heading", "Subject"),
    ("g_subject_heading", "Subject (General)"),
    ("item_type", "Item Type"),
    ("collection_code", "Collection"),
    ("library_location", "Library Location"),
    ("current_library_location", "Current Library Location"),
    ("shelving_location", "Shelving Location"),
    ("full_call_number", "Full Call Number"),
    ("date_of_acquisition", "Date of Acquisition"),
    ("source_of_acquisition", "Source of Acquisition"),
    ("cost_price", "Cost/Price"),
    ("public_note", "Public Note"),
    ("parallel_title", "Parallel Title"),
]

MAX_LIST = 10


def _connect():
    try:
        return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    except Exception:
        return None


def _norm(text):
    return " ".join((text or "").lower().split())


def _rows(sql, params):
    conn = _connect()
    if conn is None:
        return []
    try:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except Exception:
        return []
    finally:
        conn.close()


def search_barcode(code):
    """Exact barcode match (TEXT; surrounding spaces ignored,
    leading zeros and letters preserved). Returns every matching
    record - duplicates are never silently reduced to one."""
    code = (code or "").strip()
    if not code:
        return []
    return _rows("SELECT * FROM library_items WHERE barcode_norm = ?"
                 " ORDER BY row_id", (code,))


def _ranked(term, column_norm, extra_where=""):
    term = _norm(term)
    if not term:
        return [], 0
    like = f"%{term}%"
    total = _rows(f"SELECT COUNT(*) AS n FROM library_items WHERE "
                  f"{column_norm} LIKE ? {extra_where}", (like,))
    total = total[0]["n"] if total else 0
    if total == 0 and len(term.split()) >= 2:
        # Word-order-free retry: catalogue authors are stored as
        # 'Surname, First name', so 'First Surname' phrases need
        # every word present, in any order.
        words = term.split()
        where = " AND ".join(f"{column_norm} LIKE ?" for _ in words)
        params = tuple(f"%{w}%" for w in words)
        total = _rows(f"SELECT COUNT(*) AS n FROM library_items "
                      f"WHERE {where} {extra_where}", params)
        total = total[0]["n"] if total else 0
        if total:
            rows = _rows(
                f"SELECT * FROM library_items WHERE {where} "
                f"{extra_where} ORDER BY row_id LIMIT {MAX_LIST}",
                params)
            return rows, total
        return [], 0
    rows = _rows(
        f"SELECT * FROM library_items WHERE {column_norm} LIKE ? "
        f"{extra_where} ORDER BY CASE WHEN {column_norm} = ? THEN 0 "
        f"WHEN {column_norm} LIKE ? THEN 1 ELSE 2 END, row_id "
        f"LIMIT {MAX_LIST}",
        (like, term, term + "%"))
    return rows, total


def search_isbn(isbn):
    """Exact ISBN match (hyphens/spaces ignored on both sides).
    Used by the Book Scanner when a cover/back shows an ISBN.
    Returns every matching record."""
    digits = "".join(ch for ch in (isbn or "") if ch.isalnum())
    if len(digits) < 10:
        return []
    return _rows(
        "SELECT * FROM library_items WHERE "
        "REPLACE(REPLACE(isbn, '-', ''), ' ', '') = ? ORDER BY row_id",
        (digits,))


def search_title(term):
    """Full/partial title search. Returns (rows, total_matches)."""
    return _ranked(term, "title_norm")


def search_author(term):
    """Full/partial author search. Returns (rows, total_matches)."""
    return _ranked(term, "author_norm")


def _clean_value(col, value):
    """Display cleanup only: Excel stored some prices as binary
    floats (5.0999999999999996 for 5.10) - show those rounded to
    2 decimals. The stored record itself is never changed."""
    value = (value or "").strip()
    if col == "cost_price" and value:
        try:
            f = float(value)
            if abs(f - round(f, 2)) > 0:
                return f"{f:.2f}"
        except ValueError:
            pass
    return value


def format_record(rec, roman_urdu=False):
    """Complete details of one record (non-empty fields only)."""
    lines = [f"📚 **{SOURCE_LABEL}**", "", "**Book Details**", ""]
    for col, label in FIELDS:
        val = _clean_value(col, rec.get(col))
        if val:
            lines.append(f"- **{label}:** {val}")
    lines.append("")
    lines.append(f"_{AVAILABILITY_NOTE}_")
    if roman_urdu:
        lines.append(f"_{AVAILABILITY_NOTE_RU}_")
    return "\n".join(lines)


def format_records(records, roman_urdu=False):
    """Barcode result: one record -> full details; several ->
    full details of each (duplicates are shown, never hidden)."""
    if len(records) == 1:
        return format_record(records[0], roman_urdu)
    head = (f"📚 **{SOURCE_LABEL}**\n\n"
            + (f"Is barcode ke **{len(records)} records** mile hain "
               "(dataset mein yeh barcode ek se zyada records mein "
               "aata hai — tamam records dikhaye ja rahe hain):"
               if roman_urdu else
               f"**{len(records)} records** share this barcode in "
               "the provided dataset — all of them are shown below:"))
    parts = [head]
    for i, rec in enumerate(records, 1):
        parts.append(f"\n### Record {i}\n")
        parts.append(format_record(rec, roman_urdu))
    return "\n".join(parts)


def format_list(rows, total, kind, term, roman_urdu=False):
    """Numbered short list for title/author searches; each entry
    carries its barcode so the student can open full details."""
    if len(rows) == 1 and total == 1:
        return format_record(rows[0], roman_urdu)
    if roman_urdu:
        head = (f"📚 **{SOURCE_LABEL}**\n\n"
                f"**{total} kitabein** milein"
                f" ({'title' if kind == 'title' else 'author'}: "
                f"“{term}”):")
        more = (f"\n\n…aur {total - len(rows)} mazeed. Search "
                "zara specific kar dein.")
        tail = ("\n\nKisi kitab ki **mukammal tafseel** ke liye "
                "uska **barcode** number likh dein (masalan: "
                "`barcode 20088`).")
    else:
        head = (f"📚 **{SOURCE_LABEL}**\n\n"
                f"**{total} book(s)** matched "
                f"({'title' if kind == 'title' else 'author'}: "
                f"“{term}”):")
        more = (f"\n\n…and {total - len(rows)} more. Please narrow "
                "your search.")
        tail = ("\n\nFor **complete details** of a book, type its "
                "**barcode** number (for example: `barcode 20088`).")
    lines = [head, ""]
    for i, rec in enumerate(rows, 1):
        bits = [f"**{(rec.get('title') or '').strip() or '(no title)'}**"]
        author = (rec.get("author") or "").strip()
        if author:
            bits.append(f"by {author}")
        year = (rec.get("year_of_publication") or "").strip()
        if year:
            bits.append(f"({year})")
        barcode = (rec.get("barcode") or "").strip()
        if barcode:
            bits.append(f"· Barcode: {barcode}")
        lines.append(f"{i}. " + " ".join(bits))
    if total > len(rows):
        lines.append(more)
    lines.append(tail)
    lines.append("")
    lines.append(f"_{AVAILABILITY_NOTE}_")
    if roman_urdu:
        lines.append(f"_{AVAILABILITY_NOTE_RU}_")
    return "\n".join(lines)


def not_found_barcode(code, roman_urdu=False):
    if roman_urdu:
        return (f"📚 **{SOURCE_LABEL}**\n\n"
                f"Barcode **{code}** ka koi record provided "
                "catalogue dataset mein nahi mila. Number dobara "
                "check karke likhein, ya kitab ke **title** ya "
                "**author** se search kar lein.")
    return (f"📚 **{SOURCE_LABEL}**\n\n"
            f"**Book record not found** for barcode **{code}** in "
            "the provided catalogue dataset. Please check the "
            "number and try again, or search by **title** or "
            "**author** instead.")
