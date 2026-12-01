"""Ingestion — đưa một file thành chunk + vector trong MongoDB.

extract.py   file → section (theo trang / sheet)
chunking.py  section → chunk (~chunk_size ký tự, có overlap)
embedding.py chunk / câu hỏi → vector (sentence-transformers, chạy local)
pipeline.py  hàng đợi nền: extract → chunk → embed → lưu MongoDB
"""
