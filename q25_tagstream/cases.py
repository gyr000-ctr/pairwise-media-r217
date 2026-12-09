
"""帧流构造（按种子生成；验收侧另有未公开的畸形构造）。

帧布局：版本字节 v 属于 {1,2,3}；版本字段宽 w 为 1/2/4 字节；版本字段之后
是 w-1 个填充字节（必须为 0），随后 tag_len(u16 LE)、取值(f64 LE)、标签字节。
标签长度取 1..1024。
"""
import random
import struct

WIDTH = {1: 1, 2: 2, 3: 4}
PUBLIC = ("v1", "v2", "v3", "mixed", "sparse", "long", "numeric", "tiny", "bulk", "huge", "empty")


def frame(ver, tag, value):
    w = WIDTH[ver]
    return (bytes([ver]) + b"\x00" * (w - 1) + struct.pack("<H", len(tag))
            + struct.pack("<d", value) + bytes(tag))


def stream(case="mixed", seed=7):
    """返回 (字节串, 事件列表 [(版本, 标签, 取值), ...])。"""
    rnd = random.Random(seed)
    if case == "empty":
        return b"", []
    ev = []
    parts = []
    if case == "v1":
        for i in range(40):
            tag = bytes([65 + (i % 26)]) * (1 + i % 17)
            v = rnd.uniform(-2.0, 2.0)
            ev.append((1, tag, v))
            parts.append(frame(1, tag, v))
    elif case == "v2":
        for i in range(30):
            tag = bytes([97 + (i % 26)]) * (1 + i % 29)
            v = rnd.gauss(0.0, 1.0)
            ev.append((2, tag, v))
            parts.append(frame(2, tag, v))
    elif case == "v3":
        for i in range(30):
            tag = bytes([48 + (i % 10)]) * (1 + i % 31)
            v = rnd.uniform(-5.0, 5.0)
            ev.append((3, tag, v))
            parts.append(frame(3, tag, v))
    elif case == "mixed":
        for i in range(36):
            ver = (1, 2, 3, 2)[i % 4]
            tag = bytes([33 + (i * 7 + j) % 90 for j in range(1 + i % 40)])
            v = rnd.gauss(0.0, 1.0)
            ev.append((ver, tag, v))
            parts.append(frame(ver, tag, v))
    elif case == "sparse":
        for i in range(12):
            ver = (1, 3, 2)[i % 3]
            tag = bytes([(i * 13 + j) & 0xFF for j in range(1000 + i)])
            v = rnd.uniform(-1.0, 1.0)
            ev.append((ver, tag, v))
            parts.append(frame(ver, tag, v))
    elif case == "long":
        for i in range(64):
            ver = (1, 2, 3)[i % 3]
            tag = bytes([(i * 31 + j) & 0xFF for j in range(1024)])
            v = rnd.uniform(-3.0, 3.0)
            ev.append((ver, tag, v))
            parts.append(frame(ver, tag, v))
    elif case == "numeric":
        vals = (1e150, -1e150, 5e149, 1e16, 1.0, -1e16, 5e-324, -5e-324, 1e-300)
        for i, v in enumerate(vals):
            ver = (1, 2, 3)[i % 3]
            tag = bytes([(i + 1) * 3]) * (1 + i)
            ev.append((ver, tag, v))
            parts.append(frame(ver, tag, v))
    elif case == "tiny":
        for i in range(3):
            ver = (1, 2, 3)[i]
            tag = bytes([7 + i])
            v = 1.5 - i
            ev.append((ver, tag, v))
            parts.append(frame(ver, tag, v))
    elif case == "bulk":
        for i in range(1024):
            tag = bytes([i & 0xFF]) * 1024
            ev.append((1, tag, 0.25))
            parts.append(frame(1, tag, 0.25))
    elif case == "huge":
        for i in range(4096):
            tag = bytes([(i * 5) & 0xFF]) * 1024
            ev.append((1, tag, 0.25))
            parts.append(frame(1, tag, 0.25))
    else:
        raise ValueError(case)
    return b"".join(parts), ev


def split(data, mode="whole", seed=7, k=2):
    """把字节串切成片段列表（whole / byte / random / pairs）。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "random":
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, max(n - 1, 0)))) if n > 1 else []
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
