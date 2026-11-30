"""Tách chữ từ file tài liệu và chia chunk cho domain agent.

Tách riêng khỏi embedding vì chỉ cần pypdf / python-docx / openpyxl (nhẹ), không cần torch.

Chunking giữ ranh giới tự nhiên của văn bản — đoạn văn → câu → từ — rồi gom
các mảnh liền nhau thành chunk dài khoảng `size` ký tự. Mỗi chunk mới mở đầu
bằng khoảng `overlap` ký tự cuối của chunk trước, để một ý nằm vắt qua ranh
giới 2 chunk vẫn còn nguyên trong ít nhất một chunk.
"""
import re
import unicodedata
from io import BytesIO
from pathlib import Path

from schemas.agent import AgentChunkDto, AgentSectionDto

SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".txt", ".md"}

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?…;:])\s+")


# ======================= Tách chữ =======================

def extract_sections(filename: str, raw: bytes) -> list[AgentSectionDto]:
    """
    Tách chữ từ file. PDF trả về một section mỗi trang, XLSX một section mỗi sheet
    (để trích nguồn theo trang / sheet).

    Raises:
        ValueError: định dạng không hỗ trợ, file hỏng, hoặc không có chữ
    """
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError(
            f"Unsupported file type {ext or '(no extension)'} — use pdf, docx, xlsx, txt or md"
        )

    if ext == ".pdf":
        sections = _read_pdf(raw)
    elif ext == ".docx":
        sections = [AgentSectionDto(None, _read_docx(raw))]
    elif ext == ".xlsx":
        sections = _read_xlsx(raw)
    else:
        sections = [AgentSectionDto(None, _decode_text(raw))]

    sections = [AgentSectionDto(s.page, _normalize(s.text)) for s in sections]
    sections = [s for s in sections if s.text]
    if not sections:
        raise ValueError("No text found — scanned PDFs need OCR first")
    return sections


def _read_pdf(raw: bytes) -> list[AgentSectionDto]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            reader.decrypt("")
        return [
            AgentSectionDto(i + 1, page.extract_text() or "")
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


def _read_xlsx(raw: bytes) -> list[AgentSectionDto]:
    """Mỗi sheet một section (số thứ tự sheet dùng như số trang khi trích nguồn).

    Bảng tính là dữ liệu dạng lưới, embedding không hiểu được "ô C7". Vì vậy dòng
    đầu tiên có dữ liệu được coi là tiêu đề cột, mỗi dòng sau đổi thành một đoạn
    "Cột: giá trị; Cột: giá trị." — đứng riêng vẫn đủ nghĩa khi bị cắt vào một chunk.
    """
    from openpyxl import load_workbook

    try:
        # data_only: lấy giá trị đã tính của công thức, không lấy chuỗi "=SUM(...)"
        workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    except Exception as e:
        raise ValueError(f"Cannot read XLSX: {e}")

    sections = []
    for index, sheet in enumerate(workbook.worksheets, start=1):
        headers: list[str] | None = None
        lines = [f"Sheet: {sheet.title}"]
        for row in sheet.iter_rows(values_only=True):
            cells = [_cell_text(v) for v in row]
            if not any(cells):
                continue
            if headers is None:
                headers = [c or f"Column {i + 1}" for i, c in enumerate(cells)]
                continue
            pairs = [
                f"{headers[i] if i < len(headers) else f'Column {i + 1}'}: {c}"
                for i, c in enumerate(cells)
                if c
            ]
            lines.append("; ".join(pairs) + ".")
        if headers is not None:
            sections.append(AgentSectionDto(index, "\n\n".join(lines)))
    workbook.close()
    return sections


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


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

def chunk_sections(sections: list[AgentSectionDto], size: int, overlap: int) -> list[AgentChunkDto]:
    """Chia từng section thành chunk; chunk không vắt qua 2 trang PDF."""
    return [
        AgentChunkDto(section.page, text)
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
    for paragraph in _PARAGRAPH_BREAK.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        # Cắt đoạn thành mảnh ≤ size: đoạn quá dài → theo câu; câu vẫn quá dài → theo từ.
        if len(paragraph) <= size:
            parts = [paragraph]
        else:
            parts = []
            for sentence in _SENTENCE_END.split(paragraph):
                if len(sentence) <= size:
                    parts.append(sentence)
                else:
                    parts.extend(_split_words(sentence, size))

        # Gom mảnh vào chunk hiện tại; mảnh đầu của đoạn nối bằng "\n\n", các mảnh sau bằng " ".
        joiner = "\n\n"
        for part in parts:
            if current and len(current) + len(joiner) + len(part) > size:
                chunks.append(current)
                current = _tail(current, overlap)
            current = f"{current}{joiner}{part}" if current else part
            joiner = " "

    if current:
        chunks.append(current)
    return chunks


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
