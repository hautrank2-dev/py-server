"""Bước 2 của ingestion: chia section thành chunk.

Chunking giữ ranh giới tự nhiên của văn bản — đoạn văn → câu → từ — rồi gom
các mảnh liền nhau thành chunk dài khoảng `size` ký tự. Mỗi chunk mới mở đầu
bằng khoảng `overlap` ký tự cuối của chunk trước, để một ý nằm vắt qua ranh
giới 2 chunk vẫn còn nguyên trong ít nhất một chunk.
"""
import re

from schemas.agent import AgentChunkDto, AgentSectionDto

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?…;:])\s+")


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
