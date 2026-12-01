---
paths:
  - "src/**/*.py"
  - "scripts/**/*.py"
---

# Cấu trúc tầng `service/` và `schemas/`

## Một domain = một file, dài quá thì thành folder

- Mỗi domain/media có **đúng một file** ở mỗi tầng: `api/image.py`, `service/image.py`, `schemas/image.py`.
- Khi file đó **dài quá (~400 dòng) hoặc gánh nhiều trách nhiệm**, đổi thành **package cùng tên** và tách theo trách nhiệm — không tạo file phẳng có prefix kiểu `service/face_index.py`, `service/face_search.py`.
- Hiện tại:

  ```
  src/
  ├── api/              # router: luôn 1 file / domain (face.py, hls.py, image.py) + common.py
  ├── service/
  │   └── face.py  hls.py  image.py
  └── schemas/
      └── common.py  face.py  image.py
  ```

- Không gộp 2 domain vào cùng package; không tách domain nhỏ thành folder khi chưa cần.
- Trong package domain, nhóm module theo **giai đoạn xử lý** thành package con khi một giai đoạn có
  từ 3 module trở lên, hoặc có nhiều cách làm cùng một việc (mỗi cách một file, `__init__.py` chỉ
  chọn và chuyển việc). Module dùng chung cho cả domain giữ ở gốc package.
- Thêm một nhà cung cấp bên ngoài: dùng SDK chính thức của họ trong file riêng, không ép qua lớp
  tương thích của SDK khác.

## Import trong package service

- Import module con kèm **alias có prefix domain** để call site rõ nguồn gốc và không đụng tên biến:

  ```python
  from service.face import index as face_index
  face_index.index_bucket(...)
  ```

- Mỗi module con một dòng import, không gộp `from service.face import index, search`.

## Schemas dạng package

- Mọi type của domain đã tách package có **prefix tên domain** + suffix loại: `FaceIndexResultModel`, `FaceModelEnum`.
- Mỗi file trong package một nhóm (enums / dto / theo thực thể). File con import từ file anh em, tránh import vòng.
- `schemas/<domain>/__init__.py` **re-export toàn bộ** type; tầng `api`/`service` import từ package.
- Đổi tên type làm đổi tên component trong OpenAPI (không đổi JSON). Kiểm tra client `../util4us/src/types/`.

## Sau khi refactor cấu trúc

- Dùng `git mv` để giữ lịch sử.
- Cập nhật mọi đường dẫn trong docstring, `docs/` và `scripts/`.
- Kiểm tra: `.venv/Scripts/python.exe -m compileall -q src scripts`, rồi import app (`cd src && python -c "import main"`) và gọi thử vài endpoint bằng `fastapi.testclient`.
