"""视频转文字（spec [2026-10-23] §200，视频出方案的第一步）：取出声音，按段转写，按句标出自第几秒。

- 取声音用 PyAV（自带 FFmpeg 库，BSD / LGPL，见 web/THIRD-PARTY.md），转成 16kHz 单声道；
  转写用 §199 的同一个语音模型（asr.py），健身词按同一张纠错表纠。
- 长录音按段转：每段 10–25 秒，在这段里最安静的地方切开，免得把一句话切成两半；
  模型给出每个字的时间，按句号、问号、叹号分句，每句记它第一个字的时间。
- 画面（§337 需求 10）：每 2 秒取一帧，缩成小灰度图和上一张留下的比，没变化的（同一屏字）、一片纯色的丢掉，
  最多留 20 张小 JPEG，出方案时一次交给看图模型读出画面上的字。取不出画面不影响只用声音的那条路。
- 转写质量（§337 需求 11）：每分钟字数太少、没字的时段太多时标出来，页面提示"声音不清楚，方案可能不全"。
- 这里只管算，不碰文件以外的东西：存、排队、进度在 web_video.py。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ironm_agent import asr

RATE = 16000
MAX_SECONDS = 30 * 60  # 最长 30 分钟
MAX_BYTES = 500 * 1024 * 1024  # 最大 500 MB
SEG_MIN, SEG_MAX = 10.0, 25.0  # 每段 10–25 秒
FRAME = 0.03  # 找安静处时按 30 毫秒一帧算响度
SILENT = 0.01  # 一段最响处不到满幅 1%：当没人说话，不转
ENDS = "。？！?!；;"
LONG_SENTENCE = 60  # 一句超过这么多字还没句号的，在逗号处断开，免得一条太长
PAUSE = 0.8  # 两个字之间停了这么久：模型常不打句号，这里也当一句结束
# 画面（§337 需求 10）
FRAME_EVERY = 2.0  # 每隔几秒看一帧
MAX_FRAMES = 20  # 最多留几张交给看图模型（一次调用）
THUMB = (64, 36)  # 比较用的小灰度图
PIXEL_DIFF = 24  # 一个像素亮度差这么多（0–255）才算变了
CHANGED = 0.02  # 变了的像素超过 2% 才算换了画面；只换了一行字也能过（字幕一行约占小图的 3–5%）
FLAT = 6.0  # 小图亮度的标准差不到这个：一片纯色（黑场、转场），没有字
FRAME_WIDTH = 640  # 交给模型的图最宽多少像素：表格、字幕看得清，20 张一起交也不太大
FRAME_QUALITY = 70
# 转写质量（§337 需求 11）。经验值，没有拿真视频标定：口播一般每分钟 150–250 字，带音乐的跟练也有 60 字以上；
# 30 秒一格，一半以上的格子里一句话都没转出来，多半是声音太小、杂音太大或语音模型听不懂
POOR_CPM = 40  # 每分钟不到这么多字算少
POOR_EMPTY = 0.5  # 没字的时段超过这个比例算多
QUALITY_BIN = 30.0


class VideoError(ValueError):
    """视频本身的问题（打不开、没有声音、太长）：说给用户听的话。"""


class NoSpeech(VideoError):
    """转出来没有字：纯音乐、没人说话。"""


def probe_seconds(path: Path) -> float:
    """不解码，只读时长（打不开、没有声音的当场拒）。"""
    import av

    try:
        with av.open(str(path)) as c:
            if not c.streams.audio:
                raise VideoError("这个视频里没有声音")
            s = c.streams.audio[0]
            if c.duration:
                return c.duration / 1_000_000
            if s.duration and s.time_base:
                return float(s.duration * s.time_base)
            return 0.0
    except VideoError:
        raise
    except Exception as e:  # av 对坏文件、不是视频的文件抛各种错
        raise VideoError("这个文件打不开，换一个视频或声音文件试试") from e


def decode_audio(path: Path) -> Any:
    """整段声音 → 16kHz 单声道 float32（-1..1）。超过 30 分钟的停下并拒。"""
    import av
    import numpy as np

    parts: list[Any] = []
    total = 0
    limit = (MAX_SECONDS + 5) * RATE
    try:
        with av.open(str(path)) as c:
            if not c.streams.audio:
                raise VideoError("这个视频里没有声音")
            stream = c.streams.audio[0]
            resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
            for frame in c.decode(stream):
                for out in resampler.resample(frame):
                    a = out.to_ndarray().reshape(-1)
                    parts.append(a)
                    total += len(a)
                if total > limit:
                    raise VideoError("视频太长了，最长 30 分钟")
            for out in resampler.resample(None):
                parts.append(out.to_ndarray().reshape(-1))
    except VideoError:
        raise
    except Exception as e:
        raise VideoError("这个文件的声音取不出来，换一个视频或声音文件试试") from e
    if not parts:
        raise NoSpeech("这个视频里没听到人说话")
    return np.concatenate(parts).astype(np.float32)


def cut_points(samples: Any) -> list[tuple[int, int]]:
    """切成 10–25 秒一段，每次在 10–25 秒之间最安静的那一帧切。"""
    import numpy as np

    n = len(samples)
    hop = int(FRAME * RATE)
    if n == 0:
        return []
    frames = n // hop
    loud = (
        np.sqrt((samples[: frames * hop].reshape(frames, hop).astype(np.float64) ** 2).mean(axis=1))
        if frames
        else np.zeros(0)
    )
    out: list[tuple[int, int]] = []
    start = 0
    while start < n:
        if n - start <= SEG_MAX * RATE:
            out.append((start, n))
            break
        lo = -(-(start + int(SEG_MIN * RATE)) // hop)  # 向上取整：切点不早于 10 秒
        hi = (start + int(SEG_MAX * RATE)) // hop
        f = lo + int(np.argmin(loud[lo:hi]))
        end = f * hop + hop // 2
        out.append((start, end))
        start = end
    return out


def _sentences(tokens: list[str], times: list[float], offset: float) -> list[dict[str, Any]]:
    """一段里的字和时间 → [{t: 第几秒, text: 一句}]。"""
    out: list[dict[str, Any]] = []
    buf: list[str] = []
    first = 0.0

    def flush() -> None:
        text = asr.fix_words("".join(buf).strip()).rstrip("，,、")
        if text and text[-1] not in ENDS:
            text += "。"
        if text.strip("，。？！、,.?!；; "):
            out.append({"t": round(offset + first, 1), "text": text})
        buf.clear()

    last = -1.0
    for tok, t in zip(tokens, times, strict=False):
        if buf and last >= 0 and t - last >= PAUSE:
            flush()
        last = t
        if not buf:
            if tok.strip() == "" or tok in "，,、":
                continue
            first = t
        buf.append(tok)
        if tok in ENDS or (tok in "，," and len("".join(buf)) >= LONG_SENTENCE):
            flush()
    if buf:
        flush()
    return out


def transcribe_samples(
    samples: Any, progress: Callable[[float], None] | None = None
) -> list[dict[str, Any]]:
    """整段声音 → 按句的文字和时间。没转出字的抛 NoSpeech。"""
    rec = asr._get_recognizer()
    segs = cut_points(samples)
    out: list[dict[str, Any]] = []
    for i, (a, b) in enumerate(segs):
        piece = samples[a:b]
        if len(piece) and float(abs(piece).max()) >= SILENT:
            stream = rec.create_stream()
            stream.accept_waveform(RATE, piece)
            rec.decode_stream(stream)
            r = stream.result
            out += _sentences(list(r.tokens), list(r.timestamps), a / RATE)
        if progress:
            progress((i + 1) / len(segs))
    if not out:
        raise NoSpeech("这个视频里没听到人说话")
    return out


def transcribe_file(path: Path, progress: Callable[[str, float], None] | None = None) -> dict[str, Any]:
    """一个视频或声音文件 → {seconds, sentences, frames, frames_state, ms}。同步、吃 CPU：调用方放到线程里跑。
    声音出错照常抛；画面取不出（§337 需求 10）只记 frames_state="failed"，照旧只用声音。"""
    started = time.monotonic()
    if progress:
        progress("audio", 0)
    samples = decode_audio(path)
    seconds = len(samples) / RATE
    if seconds > MAX_SECONDS + 5:
        raise VideoError("视频太长了，最长 30 分钟")
    sentences = transcribe_samples(samples, (lambda p: progress("text", p)) if progress else None)
    try:
        frames = grab_frames(path)
        frames_state = "ok" if frames else "none"
    except Exception:  # 取不出画面：只用声音
        frames, frames_state = [], "failed"
    return {
        "seconds": round(seconds),
        "sentences": sentences,
        "frames": frames,
        "frames_state": frames_state,
        "ms": round((time.monotonic() - started) * 1000),
    }


# ---- 画面（§337 需求 10）-----------------------------------------------------------------------------


def _thumb(frame: Any) -> Any:
    return frame.reformat(width=THUMB[0], height=THUMB[1], format="gray").to_ndarray().astype("int16")


def _jpeg(frame: Any) -> bytes:
    import io

    img = frame.to_image()
    if img.width > FRAME_WIDTH:
        img = img.resize((FRAME_WIDTH, max(1, round(img.height * FRAME_WIDTH / img.width))))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=FRAME_QUALITY)
    return buf.getvalue()


def _spread(rows: list[Any], k: int) -> list[Any]:
    """均匀挑 k 个（保留第一个和最后一个）。"""
    if len(rows) <= k:
        return rows
    if k == 1:
        return rows[:1]
    return [rows[round(i * (len(rows) - 1) / (k - 1))] for i in range(k)]


def grab_frames(path: Path, every: float = FRAME_EVERY, keep: int = MAX_FRAMES) -> list[dict[str, Any]]:
    """视频 → [{t: 第几秒, jpeg: 小图}]：每 every 秒一帧，和上一张留下的差不多的、纯色的丢掉，最多 keep 张（均匀挑）。
    没有画面（声音文件）返回空；打不开抛 VideoError（调用方吞掉，照旧只用声音）。"""
    import av

    kept: list[dict[str, Any]] = []
    last = None
    next_t = 0.0
    try:
        with av.open(str(path)) as c:
            if not c.streams.video:
                return []
            vs = c.streams.video[0]
            vs.thread_type = "AUTO"
            for frame in c.decode(vs):
                t = frame.time
                if t is None or t + 1e-6 < next_t:
                    continue
                if t > MAX_SECONDS + 5:
                    break
                next_t = (int(t / every) + 1) * every
                small = _thumb(frame)
                if float(small.std()) < FLAT:
                    continue
                if last is not None and float((abs(small - last) > PIXEL_DIFF).mean()) <= CHANGED:
                    continue
                last = small
                kept.append({"t": round(float(t), 1), "jpeg": _jpeg(frame)})
                if len(kept) > keep * 2:  # 一路变的视频（镜头一直在动）：边取边隔一张丢一张，内存不涨
                    kept = kept[::2]
                    every *= 2
    except Exception as e:  # av 对坏文件抛各种错
        raise VideoError("这个视频的画面取不出来") from e
    return _spread(kept, keep)


# ---- 转写质量（§337 需求 11）--------------------------------------------------------------------------


def quality(sentences: list[dict[str, Any]], seconds: float) -> dict[str, Any]:
    """{cpm: 每分钟几个字, empty: 没字的时段占几成, poor: 是不是该提示声音不清楚}。"""
    seconds = max(float(seconds or 0), max((float(x.get("t", 0)) for x in sentences), default=0.0), 1.0)
    chars = sum(len(str(x.get("text", "")).strip("，。？！、,.?!；; ")) for x in sentences)
    cpm = chars / (seconds / 60)
    bins = max(1, round(seconds / QUALITY_BIN))  # 最后不满半格的不单算一格，短视频不会因为结尾几秒没说话被判差
    filled = {min(bins - 1, int(float(x.get("t", 0)) // QUALITY_BIN)) for x in sentences}
    empty = 1 - len(filled) / bins
    return {"cpm": round(cpm), "empty": round(empty, 2), "poor": cpm < POOR_CPM or empty > POOR_EMPTY}
