"""Tool cho agent có data source: khai báo tool, mô tả schema cho LLM, chạy lời gọi tool.

Mỗi loại truy vấn một tool, tham số `source_id` chọn database:
- query_sql    PostgreSQL / MySQL — một câu SELECT
- query_mongo  MongoDB — collection + aggregation pipeline
Schema các bảng (đọc sẵn lúc lưu data source) được ghép vào system prompt để LLM viết
truy vấn đúng tên bảng / cột mà không phải gọi thêm tool khám phá.
"""
import json
import time
import uuid

from schemas.agent import (
    AgentDataSourceTypeEnum,
    AgentLlmToolDto,
    AgentToolCallModel,
    AgentToolOutcomeDto,
)
from service.agent import connectors as agent_connectors

MAX_RESULT_CHARS = 15000  # kết quả gửi lại LLM; bảng hiện trên UI vẫn đủ row_limit dòng
_SQL_TYPES = (AgentDataSourceTypeEnum.postgres.value, AgentDataSourceTypeEnum.mysql.value)


def build_tools(sources: list[dict]) -> list[AgentLlmToolDto]:
    """Tool theo loại database mà agent có (không có MongoDB thì không có query_mongo…)."""
    tools = []
    sql_ids = [str(s["_id"]) for s in sources if s["type"] in _SQL_TYPES]
    mongo = [s for s in sources if s["type"] == AgentDataSourceTypeEnum.mongodb.value]
    if sql_ids:
        tools.append(AgentLlmToolDto(
            name="query_sql",
            description=(
                "Run ONE read-only SQL SELECT on a PostgreSQL / MySQL data source listed in "
                "the system prompt and get the rows back. Use the exact table and column names "
                "from the schema. Prefer COUNT / SUM / GROUP BY over listing rows when the "
                "question asks for numbers. Results are capped, so filter and aggregate."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "source_id": {"type": "string", "enum": sql_ids},
                    "sql": {"type": "string", "description": "A single SELECT statement"},
                },
                "required": ["source_id", "sql"],
            },
        ))
    if mongo:
        tools.append(AgentLlmToolDto(
            name="query_mongo",
            description=(
                "Run a read-only MongoDB aggregation pipeline on one collection of a MongoDB "
                "data source listed in the system prompt and get the documents back. Use "
                "$match / $project / $group / $count / $sort / $lookup. Write ObjectIds as "
                '{"$oid": "<24 hex>"} and dates as {"$date": "2026-01-31T00:00:00Z"}. Prefer '
                "$count / $group over listing documents when the question asks for numbers."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "source_id": {"type": "string", "enum": [str(s["_id"]) for s in mongo]},
                    "collection": {"type": "string"},
                    "pipeline": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": 'Aggregation stages, e.g. [{"$match": {"status": "new"}}, {"$count": "n"}]',
                    },
                },
                "required": ["source_id", "collection", "pipeline"],
            },
        ))
    return tools


def system_section(sources: list[dict]) -> str:
    """Mô tả các database + schema, nối vào cuối system prompt của agent."""
    lines = [
        "## Databases",
        "You can query these read-only databases with the tools "
        f"({', '.join(t.name for t in build_tools(sources))}). Use them for questions about "
        "records, counts, lists, totals or rankings; use the <context> passages for policies "
        "and documents. Questions about the structure itself (which tables / collections exist, "
        "their fields) are answered from the schema below, without a query. Base numbers only "
        "on tool results, never guess. If a query fails, read the error, fix the query and try "
        "again. Do not show internal IDs unless asked.",
    ]
    for source in sources:
        database = f", database {source['database']}" if source.get("database") else ""
        lines.append(
            f"\n### source_id {source['_id']}: {source['name']} ({source['type']}{database})"
        )
        if source.get("description"):
            lines.append(source["description"])
        lines.append(f"At most {source.get('row_limit', 50)} rows are returned per query.")
        schemas = {s["name"]: s for s in source.get("table_schemas", [])}
        for table in agent_connectors.allowed_tables(source):
            schema = schemas.get(table["name"], {})
            size = f" (~{schema['n_rows']} rows)" if schema.get("n_rows") is not None else ""
            note = f": {table['description']}" if table.get("description") else ""
            lines.append(f"- {table['name']}{size}{note}")
            fields = ", ".join(f"{f['name']} {f['type']}" for f in schema.get("fields", []))
            if fields:
                lines.append(f"  fields: {fields}")
    return "\n".join(lines)


def execute(sources: list[dict], name: str, tool_input: dict) -> AgentToolOutcomeDto:
    """Chạy một lời gọi tool của LLM. Lỗi (truy vấn sai, bị chặn…) trả về cho LLM tự sửa."""
    by_id = {str(s["_id"]): s for s in sources}
    source = by_id.get(str(tool_input.get("source_id", "")))
    call = AgentToolCallModel(
        id=uuid.uuid4().hex[:12],
        tool=name,
        source_id=source and str(source["_id"]) or str(tool_input.get("source_id", "")),
        source_name=source["name"] if source else "?",
        source_type=source["type"] if source else None,
        query=str(tool_input.get("sql") or json.dumps(tool_input, ensure_ascii=False, default=str)),
        ok=False,
    )
    started = time.perf_counter()
    try:
        if source is None:
            raise ValueError(f"Unknown source_id. Use one of: {', '.join(by_id)}")
        expected = "query_mongo" if source["type"] == "mongodb" else "query_sql"
        if name != expected:
            raise ValueError(f"{source['name']} is a {source['type']} source — use {expected}")
        query, columns, rows, truncated = agent_connectors.run(source, tool_input)
        call = call.model_copy(update={
            "query": query, "ok": True, "columns": columns, "rows": rows, "truncated": truncated,
        })
        payload = {"row_count": len(rows), "truncated": truncated, "columns": columns, "rows": rows}
        if truncated:
            payload["note"] = (
                f"Only the first {len(rows)} rows are shown — there are more. "
                "Use COUNT / $count or tighter filters instead of reading all rows."
            )
        content = json.dumps(payload, ensure_ascii=False, default=str)
        if len(content) > MAX_RESULT_CHARS:
            content = content[:MAX_RESULT_CHARS] + ' …(result cut; select fewer columns or rows)"'
        is_error = False
    except ValueError as e:
        call = call.model_copy(update={"error": str(e)})
        content, is_error = json.dumps({"error": str(e)}, ensure_ascii=False), True
    call.elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    return AgentToolOutcomeDto(content=content, is_error=is_error, call=call.model_dump(mode="json"))
