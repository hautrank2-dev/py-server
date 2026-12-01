"""RAG — trả lời câu hỏi dựa trên tài liệu.

retrieval.py tìm top-k chunk gần câu hỏi nhất (cosine, local hoặc Atlas)
clock.py     ngày hôm nay + đổi "yesterday", "last week"… thành ngày cụ thể
chat.py      ghép prompt (context + lịch sử), gọi LLM, lưu hội thoại, API ask
"""
