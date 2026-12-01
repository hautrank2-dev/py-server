"""Bước 1 của ingestion: tách chữ từ file (pdf / docx / xlsx / txt / md) thành section.

PDF một section mỗi trang, XLSX một section mỗi sheet (để trích nguồn theo trang / sheet),
các định dạng khác một section cho cả file. Chỉ cần pypdf / python-docx / openpyxl, không cần torch.
"""
import re
import unicodedata
from io import BytesIO
from pathlib import Path

from schemas.agent import AgentSectionDto

SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".txt", ".md"}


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
