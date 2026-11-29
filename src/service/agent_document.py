"""Tách chữ từ file tài liệu và chia chunk cho domain agent.

Tách riêng khỏi embedding vì chỉ cần pypdf / python-docx (nhẹ), không cần torch.

Chunking giữ ranh giới tự nhiên của văn bản — đoạn văn → câu → từ — rồi gom
các mảnh liền nhau thành chunk dài khoảng `size` ký tự. Mỗi chunk mới mở đầu
bằng khoảng `overlap` ký tự cuối của chunk trước, để một ý nằm vắt qua ranh
giới 2 chunk vẫn còn nguyên trong ít nhất một chunk.
"""
import re
import unicodedata
from io import BytesIO
from pathlib import Path

from schemas.agent import ChunkDto, SectionDto

SUPPORTED_EXTS = {".pdf", ".docx", ".txt", ".md"}

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?…;:])\s+")


# ======================= Tách chữ =======================

def extract_sections(filename: str, raw: bytes) -> list[SectionDto]:
    """
    Tách chữ từ file. PDF trả về một section mỗi trang (để trích nguồn theo trang).

    Raises:
        ValueError: định dạng không hỗ trợ, file hỏng, hoặc không có chữ
    """
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError(
            f"Unsupported file type {ext or '(no extension)'} — use pdf, docx, txt or md"
        )

    if ext == ".pdf":
        sections = _read_pdf(raw)
    elif ext == ".docx":
        sections = [SectionDto(None, _read_docx(raw))]
    else:
        sections = [SectionDto(None, _decode_text(raw))]

    sections = [SectionDto(s.page, _normalize(s.text)) for s in sections]
    sections = [s for s in sections if s.text]
    if not sections:
        raise ValueError("No text found — scanned PDFs need OCR first")
    return sections


def _read_pdf(raw: bytes) -> list[SectionDto]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            reader.decrypt("")
        return [
            SectionDto(i + 1, page.extract_text() or "")
            for i, page in enumerate(reader.pages)
        ]
    except Exception as e:  # pypdf ném nhiều loại lỗi khác nhau với file hỏng
        raise ValueError(f"Cannot read PDF: {e}")


def _read_docx(raw: bytes) -> str:
    import docx

    try:
        document = docx.Document(BytesIO(raw))
    except Exception as e:
        raise ValueError(f"Cannot read DOCX: {e}")
    parts = [p.text for p in document.paragraphs]
    # Bảng nằm ngoài danh sách paragraph — nối vào cuối, mỗi hàng một dòng.
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n\n".join(parts)


def _decode_text(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1258", errors="replace")  # bảng mã tiếng Việt của Windows


def _normalize(text: str) -> str:
    # Tiếng Việt có 2 cách mã hoá dấu (dựng sẵn NFC / tổ hợp NFD) — PDF hay ra NFD.
    # Không chuẩn hoá thì "Việt" trong tài liệu và trong câu hỏi bị tách token khác nhau.
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t\f\v ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ======================= Chia chunk =======================

def chunk_sections(sections: list[SectionDto], size: int, overlap: int) -> list[ChunkDto]:
    """Chia từng section thành chunk; chunk không vắt qua 2 trang PDF."""
    return [
        ChunkDto(section.page, text)
        for section in sections
        for text in chunk_text(section.text, size, overlap)
    ]


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """
    Gom các mảnh (đoạn / câu / cụm từ) thành chunk dài khoảng `size` ký tự.

    Args:
        text (str): văn bản đã chuẩn hoá
        size (int): độ dài mục tiêu của chunk (ký tự)
        overlap (int): số ký tự cuối chunk trước lặp lại ở đầu chunk sau

    Returns:
        list[str]: các chunk theo thứ tự trong văn bản
    """
    chunks: list[str] = []
    current = ""
    for joiner, piece in _split_pieces(text, size):
        if current and len(current) + len(joiner) + len(piece) > size:
            chunks.append(current)
            current = _tail(current, overlap)
        current = f"{current}{joiner}{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


def _split_pieces(text: str, size: int) -> list[tuple[str, str]]:
    """Cắt văn bản thành mảnh ≤ size, kèm chuỗi nối với mảnh trước ("\\n\\n" hoặc " ")."""
    pieces: list[tuple[str, str]] = []
    for paragraph in _PARAGRAPH_BREAK.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        parts = [paragraph] if len(paragraph) <= size else _split_long(paragraph, size)
        joiner = "\n\n"
        for part in parts:
            pieces.append((joiner, part))
            joiner = " "
    return pieces


def _split_long(paragraph: str, size: int) -> list[str]:
    """Đoạn quá dài → cắt theo câu; câu vẫn quá dài → cắt theo từ."""
    out: list[str] = []
    for sentence in _SENTENCE_END.split(paragraph):
        if len(sentence) <= size:
            out.append(sentence)
        else:
            out.extend(_split_words(sentence, size))
    return out


def _split_words(sentence: str, size: int) -> list[str]:
    out: list[str] = []
    current = ""
    for word in sentence.split():
        while len(word) > size:  # chuỗi liền không khoảng trắng (URL, mã...) → cắt cứng
            if current:
                out.append(current)
                current = ""
            out.append(word[:size])
            word = word[size:]
        if current and len(current) + 1 + len(word) > size:
            out.append(current)
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        out.append(current)
    return out


def _tail(text: str, overlap: int) -> str:
    """Lấy khoảng `overlap` ký tự cuối, bắt đầu ở đầu một từ."""
    if overlap <= 0:
        return ""
    tail = text[-overlap:]
    if len(text) > overlap:
        cut = tail.find(" ")
        if 0 <= cut < len(tail) - 1:
            tail = tail[cut + 1:]
    return tail.strip()
