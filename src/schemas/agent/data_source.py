"""Data source: database ngoài (MongoDB / PostgreSQL / MySQL) mà agent được truy vấn chỉ đọc."""
from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from schemas.agent.enums import AgentDataSourceTypeEnum


class AgentDataSourceTableModel(BaseModel):
    """Một bảng / collection được phép đọc."""
    name: str = Field(..., min_length=1, max_length=200)
    description: str = Field("", max_length=500, description="Giải thích cho LLM bảng chứa gì")
    hidden_fields: list[str] = Field(
        default_factory=list, max_length=50,
        description="Cột / field không bao giờ được đọc hay trả về",
    )


class AgentDataSourceFieldModel(BaseModel):
    name: str
    type: str


class AgentDataSourceTableSchemaModel(BaseModel):
    """Schema đọc được từ database (SQL: information_schema; MongoDB: lấy mẫu document)."""
    name: str
    fields: list[AgentDataSourceFieldModel]
    n_rows: int | None = None  # ước lượng; None nếu không lấy được rẻ


class AgentDataSourceBaseModel(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=500)
    type: AgentDataSourceTypeEnum
    database: str = Field("", max_length=200, description="Rỗng = database trong URI")
    # True = đọc mọi bảng / collection của database; `tables` khi đó chỉ để ghi mô tả / field ẩn.
    all_tables: bool = False
    tables: list[AgentDataSourceTableModel] = Field(default_factory=list, max_length=200)
    row_limit: int = Field(50, ge=1, le=500, description="Số dòng tối đa mỗi truy vấn trả về")
    timeout_s: int = Field(5, ge=1, le=60, description="Thời gian chạy tối đa mỗi truy vấn")


class AgentDataSourceCreateModel(AgentDataSourceBaseModel):
    uri: str = Field(..., min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _need_tables(self):
        if not self.all_tables and not self.tables:
            raise ValueError("Select at least one table, or set all_tables")
        return self


class AgentDataSourceUpdateModel(BaseModel):
    """Chỉ gửi field muốn đổi. `uri` bỏ trống = giữ URI đã lưu."""
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=500)
    uri: str | None = Field(None, min_length=1, max_length=2000)
    database: str | None = Field(None, max_length=200)
    all_tables: bool | None = None
    tables: list[AgentDataSourceTableModel] | None = Field(None, max_length=200)
    row_limit: int | None = Field(None, ge=1, le=500)
    timeout_s: int | None = Field(None, ge=1, le=60)


class AgentDataSourceModel(AgentDataSourceBaseModel):
    id: str
    uri_masked: str  # URI đã che mật khẩu — URI thật không bao giờ trả về client
    table_schemas: list[AgentDataSourceTableSchemaModel]
    n_agents: int
    inspected_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AgentDataSourceProbeRequestModel(BaseModel):
    """Thử kết nối. `uri` rỗng + `source_id` = dùng URI đã lưu của data source đó."""
    type: AgentDataSourceTypeEnum
    uri: str = Field("", max_length=2000)
    source_id: str | None = None
    database: str = Field("", max_length=200)


class AgentDataSourceProbeModel(BaseModel):
    database: str           # database đang xem (đã chọn hoặc lấy từ URI)
    databases: list[str]    # rỗng nếu tài khoản không được liệt kê database
    tables: list[str]
    elapsed_ms: float


class AgentToolCallModel(BaseModel):
    """Một lần agent truy vấn data source trong lúc trả lời."""
    id: str
    tool: str
    source_id: str
    source_name: str
    source_type: AgentDataSourceTypeEnum | None = None
    query: str  # câu SQL đã chạy, hoặc pipeline MongoDB dạng JSON
    ok: bool
    error: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[dict] = Field(default_factory=list)
    truncated: bool = False  # còn dòng nhưng đã cắt ở row_limit
    elapsed_ms: float = 0.0
