"""Tạo và phục vụ HLS từ các video nguồn (live giả lập: lặp video vô hạn)."""
import math
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import imageio_ffmpeg

# Thư mục gốc project (cha của src/)
ROOT_DIR = Path(__file__).resolve().parents[2]

# Video nguồn: public/video/<name>.mp4 (cũng truy cập trực tiếp được qua /video/<name>.mp4)
VIDEO_DIR = ROOT_DIR / "public" / "video"
# Nơi cache kết quả HLS: storage/hls/<name>/ — sinh ra lúc chạy, không commit
HLS_DIR = ROOT_DIR / "storage" / "hls"

PLAYLIST_NAME = "index.m3u8"
SEGMENT_SECONDS = 4
LIVE_WINDOW_SEGMENTS = 6

# Chỉ cho phép tên an toàn để không thoát khỏi VIDEO_DIR / HLS_DIR.
# Dùng fullmatch: `$` của re.match vẫn khớp khi chuỗi có "\n" ở cuối.
NAME_PATTERN = re.compile(r"[\w-]+")
SEGMENT_PATTERN = re.compile(r"seg_(\d{3,})\.ts")

MEDIA_TYPES = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
}

# Mỗi video một lock để 2 request đồng thời không cùng chạy ffmpeg cho một video
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()

# Cache thời lượng segment theo mtime của playlist nguồn: tên -> (mtime, durations)
_durations_cache: dict[str, tuple[float, list[float]]] = {}


def _get_lock(name: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(name, threading.Lock())


def _build_hls(source: Path, out_dir: Path) -> None:
    """Chạy ffmpeg cắt `source` thành HLS (VOD) trong `out_dir`."""
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
        # Encode lại H.264/AAC và ép keyframe đúng mốc để mọi segment dài đều nhau
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT_SECONDS})",
        "-c:a", "aac", "-b:a", "128k",
        "-f", "hls",
        "-hls_time", str(SEGMENT_SECONDS),
        "-hls_playlist_type", "vod",
        "-hls_segment_filename", str(out_dir / "seg_%03d.ts"),
        str(out_dir / PLAYLIST_NAME),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-500:] or "ffmpeg failed")


def _ensure_hls(name: str) -> Path:
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError("Invalid video name")

    source = VIDEO_DIR / f"{name}.mp4"
    if not source.is_file():
        raise FileNotFoundError(f"Video '{name}' not found")

    out_dir = HLS_DIR / name
    playlist = out_dir / PLAYLIST_NAME

    with _get_lock(name):
        # Tạo mới nếu chưa có, hoặc video nguồn đã được thay bằng bản mới hơn
        if not playlist.is_file() or playlist.stat().st_mtime < source.stat().st_mtime:
            # Ghi vào thư mục tạm rồi mới đổi tên -> không bao giờ phục vụ luồng dở dang
            tmp_dir = HLS_DIR / f".{name}.tmp"
            shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir.mkdir(parents=True)
            try:
                _build_hls(source, tmp_dir)
                shutil.rmtree(out_dir, ignore_errors=True)
                tmp_dir.rename(out_dir)
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    return out_dir


def _source_segments(name: str) -> tuple[Path, list[float]]:
    """Thư mục HLS nguồn + thời lượng từng segment (đọc từ playlist VOD, có cache)."""
    out_dir = _ensure_hls(name)
    playlist = out_dir / PLAYLIST_NAME
    mtime = playlist.stat().st_mtime

    cached = _durations_cache.get(name)
    if cached and cached[0] == mtime:
        return out_dir, cached[1]

    durations = [
        float(line.split(":", 1)[1].split(",", 1)[0])
        for line in playlist.read_text(encoding="utf-8").splitlines()
        if line.startswith("#EXTINF:")
    ]
    if not durations:
        raise RuntimeError("Generated HLS playlist contains no segments")
    _durations_cache[name] = (mtime, durations)
    return out_dir, durations


def get_live_playlist(name: str, now: float | None = None) -> str:
    """
    Playlist live trượt, lặp các segment nguồn vô hạn.

    Dòng thời gian tính theo đồng hồ thật (Unix time) thay vì lúc process khởi động,
    nên mọi worker / mọi lần restart đều trả cùng một playlist tại cùng thời điểm —
    player đang xem không bị nhảy số sequence.

    Mỗi lần video quay về đầu là một điểm gián đoạn (timestamp trong .ts reset về 0)
    nên phải đánh dấu `#EXT-X-DISCONTINUITY`. Khi tag đó trôi khỏi cửa sổ, RFC 8216
    §6.2.2 bắt buộc tăng `#EXT-X-DISCONTINUITY-SEQUENCE` để player đếm đúng.

    Args:
        name: tên video (không đuôi)
        now: thời điểm (giây, Unix time); để trống = hiện tại. Dùng cho test.
    """
    _, durations = _source_segments(name)
    count = len(durations)
    cycle_duration = sum(durations)

    elapsed = time.time() if now is None else now
    cycle = int(elapsed // cycle_duration)
    position = elapsed % cycle_duration
    segment_in_cycle = 0
    for duration in durations:
        if position < duration:
            break
        position -= duration
        segment_in_cycle += 1
    segment_in_cycle = min(segment_in_cycle, count - 1)  # chặn sai số float ở cuối vòng

    current_sequence = cycle * count + segment_in_cycle
    first_sequence = max(0, current_sequence - LIVE_WINDOW_SEGMENTS + 1)

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{math.ceil(max(durations))}",
        f"#EXT-X-MEDIA-SEQUENCE:{first_sequence}",
        # Số điểm gián đoạn đã nằm trước segment đầu tiên của cửa sổ = số vòng đã qua
        f"#EXT-X-DISCONTINUITY-SEQUENCE:{first_sequence // count}",
    ]
    for sequence in range(first_sequence, current_sequence + 1):
        # Segment đầu cửa sổ đã được tính vào DISCONTINUITY-SEQUENCE ở trên -> không lặp tag
        if sequence > first_sequence and sequence % count == 0:
            lines.append("#EXT-X-DISCONTINUITY")
        lines.extend((f"#EXTINF:{durations[sequence % count]:.6f},", f"seg_{sequence:06d}.ts"))
    return "\n".join(lines) + "\n"


def get_hls_file(name: str, filename: str) -> Path:
    """Ánh xạ segment ảo của luồng live về segment nguồn tương ứng."""
    match = SEGMENT_PATTERN.fullmatch(filename)
    if not match:
        raise ValueError("Invalid HLS file name")
    out_dir, durations = _source_segments(name)
    source_index = int(match.group(1)) % len(durations)
    path = out_dir / f"seg_{source_index:03d}.ts"
    if not path.is_file():
        raise FileNotFoundError(f"HLS file '{filename}' not found")
    return path
