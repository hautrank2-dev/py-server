"""Data source MongoDB: truy vấn là một aggregation pipeline (chỉ đọc).

Pipeline đủ cho mọi câu hỏi đọc: lọc ($match), chọn field ($project), đếm / gom nhóm
($group, $count), sắp xếp, nối collection ($lookup). Trước khi chạy, pipeline được kiểm tra:
- chặn stage ghi ($out, $merge) và toán tử chạy JavaScript ($where, $function, $accumulator);
- chỉ đọc collection đã cho phép (kể cả `from` của $lookup / $graphLookup / $unionWith);
- không nhắc tới field bị ẩn (kể cả để lọc — lọc theo mật khẩu cũng là đọc mật khẩu).
Server tự thêm $limit = row_limit + 1 và maxTimeMS.
"""
import json
import threading
from datetime import datetime

from bson import json_util
from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError
from pymongo.uri_parser import parse_uri

from schemas.agent import (
    AgentDataSourceFieldModel,
    AgentDataSourceTableSchemaModel,
    AgentDataSourceTypeEnum,
)
from service.agent import connectors as agent_connectors

SAMPLE_DOCS = 20
_BLOCKED = {"$out", "$merge", "$where", "$function", "$accumulator", "$currentOp", "$listSessions"}
_FOREIGN = {"$lookup": "from", "$graphLookup": "from", "$unionWith": "coll"}
_SYSTEM_DBS = {"admin", "local", "config"}
_TYPE_NAMES = {
    type(None): "null", bool: "bool", int: "int", float: "double", str: "string",
    datetime: "date", dict: "object", list: "array",
}

_clients: dict = {}
_lock = threading.Lock()


def _client(uri: str):
    # Giữ client theo URI: pymongo tự quản lý pool kết nối. mongomock (dùng để test) giữ dữ
    # liệu trong chính client, nên cũng phải dùng lại đúng client đó.
    with _lock:
        if uri not in _clients:
            if uri.startswith("mongomock://"):
                import mongomock

                _clients[uri] = mongomock.MongoClient(tz_aware=True)
            else:
                _clients[uri] = MongoClient(
                    uri,
                    serverSelectionTimeoutMS=5000,
                    appname="ai4us-agent-datasource",
                    tz_aware=True,
                )
        return _clients[uri]


def _database_name(uri: str, database: str) -> str:
    if database.strip():
        return database.strip()
    if uri.startswith("mongomock://"):
        return uri.removeprefix("mongomock://").strip("/") or "test"
    return parse_uri(uri).get("database") or ""


def probe(type_: AgentDataSourceTypeEnum, uri: str, database: str):
    try:
        client = _client(uri)
        name = _database_name(uri, database)
        try:
            databases = sorted(d for d in client.list_database_names() if d not in _SYSTEM_DBS)
        except OperationFailure:
            databases = []  # tài khoản chỉ có quyền trên một database: không liệt kê được
        if not name and databases:
            name = databases[0]
        if not name:
            raise ValueError("Add the database name to the URI or pick one")
        tables = sorted(
            c for c in client[name].list_collection_names() if not c.startswith("system.")
        )
    except PyMongoError as e:
        raise ValueError(f"MongoDB: {e}") from e
    return name, databases, tables


def inspect(type_: AgentDataSourceTypeEnum, uri: str, database: str, tables: list[str]):
    try:
        db = _client(uri)[_database_name(uri, database)]
        existing = set(db.list_collection_names())
        missing = [t for t in tables if t not in existing]
        if missing:
            raise ValueError(f"Collection not found: {', '.join(missing)}")
        schemas = []
        for name in tables:
            types: dict[str, set[str]] = {}
            for doc in db[name].find().limit(SAMPLE_DOCS):
                for key, value in doc.items():
                    types.setdefault(key, set()).add(
                        _TYPE_NAMES.get(type(value), type(value).__name__)  # ObjectId…
                    )
            schemas.append(
                AgentDataSourceTableSchemaModel(
                    name=name,
                    fields=[
                        AgentDataSourceFieldModel(name=k, type=" | ".join(sorted(v)))
                        for k, v in types.items()
                    ],
                    n_rows=db[name].estimated_document_count(),
                )
            )
    except PyMongoError as e:
        raise ValueError(f"MongoDB: {e}") from e
    return schemas


def _check_field(field: str, hidden: set[str]) -> None:
    field = field.lstrip("$")
    # "user.password" cũng là đọc field ẩn "password": xét từng đoạn của đường dẫn.
    if any(agent_connectors.is_hidden(part, hidden) for part in field.split(".") if part):
        raise ValueError(f"Field {field!r} is hidden and cannot be used")


def _check(node, allowed: set[str], hidden: set[str]) -> None:
    """Duyệt đệ quy pipeline, ném ValueError khi gặp thứ bị chặn."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _BLOCKED:
                raise ValueError(f"{key} is not allowed (read-only)")
            if key in _FOREIGN:
                foreign = value.get(_FOREIGN[key]) if isinstance(value, dict) else value
                if foreign not in allowed:
                    raise ValueError(
                        f"{key} may only read allowed collections: {', '.join(sorted(allowed))}"
                    )
            if not key.startswith("$"):
                _check_field(key, hidden)
            _check(value, allowed, hidden)
    elif isinstance(node, list):
        for item in node:
            _check(item, allowed, hidden)
    elif isinstance(node, str) and node.startswith("$") and not node.startswith("$$"):
        _check_field(node, hidden)


def run(type_: AgentDataSourceTypeEnum, source: dict, tool_input: dict):
    collection = str(tool_input.get("collection", "")).strip()
    allowed = {t["name"] for t in agent_connectors.allowed_tables(source)}
    if collection not in allowed:
        raise ValueError(
            f"Collection {collection!r} is not allowed. Allowed: {', '.join(sorted(allowed))}"
        )
    pipeline = tool_input.get("pipeline", [])
    if isinstance(pipeline, str):  # model nhỏ hay gửi pipeline dạng chuỗi JSON
        try:
            pipeline = json.loads(pipeline)
        except json.JSONDecodeError as e:
            raise ValueError(f"pipeline is not valid JSON: {e}") from e
    if isinstance(pipeline, dict):
        pipeline = [pipeline]
    if not isinstance(pipeline, list) or not all(
        isinstance(stage, dict) and len(stage) == 1 and next(iter(stage)).startswith("$")
        for stage in pipeline
    ):
        raise ValueError('pipeline must be a list of stages, e.g. [{"$match": {...}}]')
    query = f"db.{collection}.aggregate({json.dumps(pipeline, ensure_ascii=False, default=str)})"
    hidden = agent_connectors.hidden_set(source["tables"])
    _check(pipeline, allowed, hidden)
    # Extended JSON: {"$oid": "..."} → ObjectId, {"$date": "..."} → datetime — JSON thuần
    # không biểu diễn được hai kiểu này, mà lọc theo _id / ngày là chuyện thường ngày.
    try:
        pipeline = json_util.loads(json.dumps(pipeline, default=str))
    except (TypeError, ValueError) as e:
        raise ValueError(f"Invalid $oid / $date value: {e}") from e

    limit = source.get("row_limit", 50)
    try:
        db = _client(source["uri"])[_database_name(source["uri"], source.get("database", ""))]
        docs = list(
            db[collection].aggregate(
                [*pipeline, {"$limit": limit + 1}],
                maxTimeMS=source.get("timeout_s", 5) * 1000,
            )
        )
    except PyMongoError as e:
        raise ValueError(f"MongoDB: {e}") from e
    rows = [agent_connectors.to_json(doc, hidden) for doc in docs[:limit]]
    return query, agent_connectors.columns_of(rows), rows, len(docs) > limit
