"""Tạo Vector Search index trên MongoDB Atlas cho collection `chunks` (chế độ AGENT_VECTOR_SEARCH=atlas).

Chạy một lần sau khi đã có MONGODB_URI trỏ tới Atlas (gói free M0 cũng có Vector Search):

    .venv\\Scripts\\python scripts/create_atlas_vector_indexes.py

Mỗi model embedding một index vì số chiều khác nhau (bge-base-en: 768, minilm: 384):

    chunks_bge_base_en → path vectors.bge_base_en, 768 chiều, cosine, lọc theo kb_id
    chunks_minilm      → path vectors.minilm,      384 chiều, cosine, lọc theo kb_id

Index build bất đồng bộ trên Atlas (vài chục giây tới vài phút) — xem trạng thái ở
Atlas UI → Search & Vector Search. Trong lúc đó $vectorSearch trả về rỗng.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from pymongo.operations import SearchIndexModel  # noqa: E402

from schemas.agent import AgentEmbeddingModelEnum  # noqa: E402
from service.agent import db as agent_db  # noqa: E402
from service.agent.ingestion import embedding as agent_embedding  # noqa: E402


def main() -> None:
    db = agent_db.get_db()
    existing = {index["name"] for index in db.chunks.list_search_indexes()}
    for model in AgentEmbeddingModelEnum:
        name = agent_db.atlas_index_name(model)
        if name in existing:
            print(f"= {name} đã có")
            continue
        definition = {
            "fields": [
                {
                    "type": "vector",
                    "path": agent_db.vector_path(model),
                    "numDimensions": agent_embedding.EMBEDDING_SPECS[model].dim,
                    "similarity": "cosine",
                },
                {"type": "filter", "path": "kb_id"},
            ]
        }
        db.chunks.create_search_index(
            SearchIndexModel(definition=definition, name=name, type="vectorSearch")
        )
        print(f"+ {name} đang build")


if __name__ == "__main__":
    main()
