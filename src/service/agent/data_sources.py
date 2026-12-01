"""Data source: lưu cấu hình database ngoài mà agent được truy vấn (collection `data_sources`).

URI kết nối (có mật khẩu) chỉ nằm ở server: API luôn trả `uri_masked`. Mỗi lần lưu, server
kết nối thử và đọc schema các bảng được phép (`table_schemas`) — schema này được gửi cho LLM
lúc trả lời nên không phải đọc lại database ở mỗi câu hỏi.

Tính năng tắt mặc định (AGENT_DATA_SOURCES=1 để bật): API của RAG Studio không có đăng nhập,
nên một server deploy công khai không được giữ URI database của ai.
"""
import os
import time

from schemas.agent import (
    AgentDataSourceCreateModel,
    AgentDataSourceModel,
    AgentDataSourceProbeModel,
    AgentDataSourceProbeRequestModel,
    AgentDataSourceTypeEnum,
    AgentDataSourceUpdateModel,
)
from service.agent import connectors as agent_connectors
from service.agent import db as agent_db

FIELDS = (
    "name", "description", "type", "database", "all_tables", "tables", "row_limit", "timeout_s",
)
MAX_ALL_TABLES = 100  # all_tables: đọc schema tối đa chừng này bảng (prompt không phình quá)


def enabled() -> bool:
    return os.getenv("AGENT_DATA_SOURCES", "").strip().lower() in ("1", "true", "yes", "on")


def require_enabled() -> None:
    """
    Raises:
        PermissionError: tính năng đang tắt trên server này
    """
    if not enabled():
        raise PermissionError(
            "Data sources are disabled on this server — set AGENT_DATA_SOURCES=1 in "
            "py-server/.env and restart (only on a server that is not public)"
        )


def _model(record: dict, n_agents: int) -> AgentDataSourceModel:
    return AgentDataSourceModel(
        id=str(record["_id"]),
        uri_masked=agent_connectors.mask_uri(record["uri"]),
        table_schemas=record.get("table_schemas", []),
        n_agents=n_agents,
        inspected_at=record.get("inspected_at"),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
        **{field: record[field] for field in FIELDS if field in record},
    )


def get_record(source_id: str) -> dict:
    db = agent_db.get_db()
    return agent_db.find_or_404(
        db.data_sources, agent_db.oid(source_id, "Data source"), "Data source"
    )


def list_data_sources() -> list[AgentDataSourceModel]:
    require_enabled()
    db = agent_db.get_db()
    counts: dict = {}
    for agent in db.agents.find({"data_source_ids.0": {"$exists": True}}, {"data_source_ids": 1}):
        for source_id in agent["data_source_ids"]:
            counts[source_id] = counts.get(source_id, 0) + 1
    return [
        _model(r, counts.get(r["_id"], 0))
        for r in db.data_sources.find().sort("updated_at", -1)
    ]


def get_data_source(source_id: str) -> AgentDataSourceModel:
    require_enabled()
    record = get_record(source_id)
    n = agent_db.get_db().agents.count_documents({"data_source_ids": record["_id"]})
    return _model(record, n)


def probe(body: AgentDataSourceProbeRequestModel) -> AgentDataSourceProbeModel:
    """
    Kết nối thử, liệt kê database + bảng để chọn trên form.

    Raises:
        ValueError: thiếu URI, URI sai loại, không kết nối được
    """
    require_enabled()
    uri = body.uri.strip()
    if not uri:
        if not body.source_id:
            raise ValueError("Enter a connection URI")
        record = get_record(body.source_id)
        if record["type"] != body.type.value:
            raise ValueError("Enter a new URI when changing the database type")
        uri = record["uri"]
    started = time.perf_counter()
    database, databases, tables = agent_connectors.probe(body.type, uri, body.database)
    return AgentDataSourceProbeModel(
        database=database,
        databases=databases,
        tables=tables,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )


def _clean_tables(tables: list[dict]) -> list[dict]:
    """Bỏ bảng trùng, chuẩn hoá danh sách field ẩn."""
    seen, result = set(), []
    for table in tables:
        name = table["name"].strip()
        if name and name not in seen:
            seen.add(name)
            hidden = [f.strip() for f in table.get("hidden_fields", []) if f.strip()]
            result.append({
                "name": name,
                "description": table.get("description", "").strip(),
                "hidden_fields": list(dict.fromkeys(hidden)),
            })
    return result


def _inspect(type_: AgentDataSourceTypeEnum, uri: str, database: str, tables: list[dict], all_tables: bool):
    """
    Đọc schema bảng được phép. `all_tables`: liệt kê mọi bảng của database rồi đọc hết.

    Raises:
        ValueError: không kết nối được, bảng không tồn tại, hoặc quá MAX_ALL_TABLES bảng
    """
    if all_tables:
        _, _, names = agent_connectors.probe(type_, uri, database)
        if len(names) > MAX_ALL_TABLES:
            raise ValueError(
                f"The database has {len(names)} tables — select up to {MAX_ALL_TABLES} instead"
            )
        if not names:
            raise ValueError("The database has no tables")
        tables = agent_connectors.allowed_tables({
            "all_tables": True, "tables": tables, "table_schemas": [{"name": n} for n in names],
        })
    elif not tables:
        raise ValueError("Select at least one table, or read all tables")
    return agent_connectors.inspect(type_, uri, database, tables)


def create_data_source(body: AgentDataSourceCreateModel) -> AgentDataSourceModel:
    """
    Raises:
        ValueError: URI sai loại, không kết nối được, bảng không tồn tại
    """
    require_enabled()
    data = body.model_dump(mode="json")
    uri = agent_connectors.check_uri(body.type, body.uri)
    tables = _clean_tables(data["tables"])
    schemas = _inspect(body.type, uri, body.database.strip(), tables, body.all_tables)
    now = agent_db.now()
    record = {
        **{field: data[field] for field in FIELDS},
        "name": body.name.strip(),
        "database": body.database.strip(),
        "tables": tables,
        "uri": uri,
        "table_schemas": [s.model_dump() for s in schemas],
        "inspected_at": now,
        "created_at": now,
        "updated_at": now,
    }
    result = agent_db.get_db().data_sources.insert_one(record)
    return get_data_source(str(result.inserted_id))


def update_data_source(source_id: str, body: AgentDataSourceUpdateModel) -> AgentDataSourceModel:
    """
    Đổi URI / database / bảng thì kết nối và đọc lại schema.

    Raises:
        ValueError: URI sai loại, không kết nối được, bảng không tồn tại
    """
    require_enabled()
    record = get_record(source_id)
    changes = body.model_dump(mode="json", exclude_none=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
    if "database" in changes:
        changes["database"] = changes["database"].strip()
    if "tables" in changes:
        changes["tables"] = _clean_tables(changes["tables"])
    type_ = AgentDataSourceTypeEnum(record["type"])
    if "uri" in changes:
        changes["uri"] = agent_connectors.check_uri(type_, changes["uri"])
    if changes.keys() & {"uri", "database", "tables", "all_tables"}:
        merged = {**record, **changes}
        schemas = _inspect(
            type_, merged["uri"], merged["database"], merged["tables"],
            merged.get("all_tables", False),
        )
        changes["table_schemas"] = [s.model_dump() for s in schemas]
        changes["inspected_at"] = agent_db.now()
    agent_db.get_db().data_sources.update_one(
        {"_id": record["_id"]}, {"$set": {**changes, "updated_at": agent_db.now()}}
    )
    return get_data_source(source_id)


def refresh_schema(source_id: str) -> AgentDataSourceModel:
    """Đọc lại schema (sau khi database đổi cấu trúc; với all_tables là lúc thấy bảng mới)."""
    require_enabled()
    record = get_record(source_id)
    schemas = _inspect(
        AgentDataSourceTypeEnum(record["type"]), record["uri"], record["database"],
        record["tables"], record.get("all_tables", False),
    )
    now = agent_db.now()
    agent_db.get_db().data_sources.update_one(
        {"_id": record["_id"]},
        {"$set": {"table_schemas": [s.model_dump() for s in schemas], "inspected_at": now}},
    )
    return get_data_source(source_id)


def delete_data_source(source_id: str) -> None:
    """Xoá data source và gỡ nó khỏi mọi agent đang dùng."""
    require_enabled()
    db = agent_db.get_db()
    record = get_record(source_id)
    db.agents.update_many(
        {"data_source_ids": record["_id"]}, {"$pull": {"data_source_ids": record["_id"]}}
    )
    db.data_sources.delete_one({"_id": record["_id"]})
