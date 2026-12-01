"""Kết nối database ngoài (data source) để agent truy vấn chỉ đọc.

mongo.py  MongoDB: truy vấn là aggregation pipeline
sql.py    PostgreSQL và MySQL / MariaDB: truy vấn là một câu SELECT

Package này chỉ chọn connector theo loại và gom các quy tắc dùng chung (che mật khẩu,
field luôn bị ẩn, đổi giá trị sang JSON). Mỗi connector tự chặn câu lệnh ghi; tài khoản
trong URI vẫn nên là tài khoản chỉ đọc — đó mới là lớp bảo vệ chắc chắn nhất.
"""
import re
from datetime import date, datetime, time
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from schemas.agent import (
    AgentDataSourceTableSchemaModel,
    AgentDataSourceTypeEnum,
)

URI_SCHEMES: dict[AgentDataSourceTypeEnum, tuple[str, ...]] = {
    AgentDataSourceTypeEnum.mongodb: ("mongodb", "mongodb+srv", "mongomock"),
    AgentDataSourceTypeEnum.postgres: ("postgres", "postgresql"),
    AgentDataSourceTypeEnum.mysql: ("mysql", "mariadb"),
}

# Field có tên thế này luôn bị ẩn, kể cả khi người cấu hình quên khai báo.
_ALWAYS_HIDDEN = re.compile(r"pass(word|wd)?$|password|secret|token|api_?key|salt|otp", re.I)
_MAX_TEXT = 500  # cắt chuỗi rất dài (mô tả, log…) để kết quả gửi LLM không phình


def check_uri(type_: AgentDataSourceTypeEnum, uri: str) -> str:
    """
    Raises:
        ValueError: URI không khớp loại database
    """
    uri = uri.strip()
    scheme = urlsplit(uri).scheme.lower()
    if scheme not in URI_SCHEMES[type_]:
        expected = " or ".join(f"{s}://" for s in URI_SCHEMES[type_] if s != "mongomock")
        raise ValueError(f"A {type_.value} URI must start with {expected}")
    return uri


def mask_uri(uri: str) -> str:
    """mongodb://user:secret@host → mongodb://user:****@host (cả query `password=`)."""
    parts = urlsplit(uri)
    netloc = parts.netloc
    if "@" in netloc:
        auth, host = netloc.rsplit("@", 1)
        user = auth.split(":", 1)[0]
        netloc = f"{user}:****@{host}" if ":" in auth else f"{user}@{host}"
    query = re.sub(r"(?i)(password|pwd)=[^&]*", r"\1=****", parts.query)
    return urlunsplit((parts.scheme, netloc, parts.path, query, ""))


def is_hidden(field: str, hidden: set[str]) -> bool:
    return field.lower() in hidden or bool(_ALWAYS_HIDDEN.search(field))


def hidden_set(tables: list[dict]) -> set[str]:
    """Mọi field bị ẩn của data source (chữ thường). Gộp chung các bảng cho đơn giản và an toàn."""
    return {f.strip().lower() for t in tables for f in t.get("hidden_fields", []) if f.strip()}


def to_json(value, hidden: set[str]):
    """Đổi giá trị từ driver sang JSON (ObjectId, Decimal, datetime…) và bỏ field bị ẩn."""
    if isinstance(value, dict):
        return {
            str(k): to_json(v, hidden) for k, v in value.items() if not is_hidden(str(k), hidden)
        }
    if isinstance(value, (list, tuple)):
        return [to_json(v, hidden) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= _MAX_TEXT else value[:_MAX_TEXT] + "…"
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<binary {len(bytes(value))} bytes>"
    if isinstance(value, UUID):
        return str(value)
    return str(value)  # ObjectId, Decimal128, Timestamp…


def _connector(type_: AgentDataSourceTypeEnum):
    if type_ == AgentDataSourceTypeEnum.mongodb:
        from service.agent.connectors import mongo as connector_mongo

        return connector_mongo
    from service.agent.connectors import sql as connector_sql

    return connector_sql


def probe(type_: AgentDataSourceTypeEnum, uri: str, database: str) -> tuple[str, list[str], list[str]]:
    """
    Kết nối thử: (database đang xem, các database, các bảng của database đó).

    Raises:
        ValueError: URI sai, không kết nối được, sai mật khẩu…
    """
    return _connector(type_).probe(type_, check_uri(type_, uri), database)


def inspect(
    type_: AgentDataSourceTypeEnum, uri: str, database: str, tables: list[dict]
) -> list[AgentDataSourceTableSchemaModel]:
    """
    Schema các bảng được phép đọc (field bị ẩn đã bỏ).

    Raises:
        ValueError: không kết nối được, hoặc có bảng không tồn tại
    """
    schemas = _connector(type_).inspect(type_, uri, database, [t["name"] for t in tables])
    hidden = hidden_set(tables)
    for schema in schemas:
        schema.fields = [f for f in schema.fields if not is_hidden(f.name, hidden)]
    return schemas


def run(source: dict, tool_input: dict) -> tuple[str, list[str], list[dict], bool]:
    """
    Chạy một truy vấn chỉ đọc trên data source: (câu truy vấn hiển thị, cột, dòng, bị cắt?).

    Raises:
        ValueError: truy vấn không hợp lệ / bị chặn, hoặc database báo lỗi
    """
    type_ = AgentDataSourceTypeEnum(source["type"])
    return _connector(type_).run(type_, source, tool_input)


def allowed_tables(source: dict) -> list[dict]:
    """
    Bảng được đọc kèm cấu hình. `all_tables`: mọi bảng đã đọc schema lần gần nhất
    (refresh schema để thấy bảng mới), cấu hình lấy từ `tables` nếu có.
    """
    if not source.get("all_tables"):
        return source["tables"]
    config = {t["name"]: t for t in source["tables"]}
    names = [s["name"] for s in source.get("table_schemas", [])]
    return [config.get(n, {"name": n, "description": "", "hidden_fields": []}) for n in names]


def columns_of(rows: list[dict]) -> list[str]:
    """Cột của bảng kết quả: field cấp đầu theo thứ tự xuất hiện."""
    return list(dict.fromkeys(key for row in rows for key in row))
