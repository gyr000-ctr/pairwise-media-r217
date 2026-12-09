
"""窗口构造（按种子生成；验收侧另有未公开的畸形构造）。

一个窗口是 (起点, 取值字节串)：每 8 字节为本机小端双精度取值，窗口长度 0..128。
窗口按起点不降序到达；同一位置的多条取值相加。
"""
import array
import os
import random

MAXLEN = 128
PUBLIC = ("uniform", "overlap", "same", "gap", "zero", "scale",
          "cancel", "subnormal", "bulk", "big", "empty")

if os.sys.byteorder != "little":
    raise RuntimeError("本机不是小端")


def _blob(vals):
    return array.array("d", vals).tobytes()


def windows(case="uniform", seed=7):
    """返回 (窗口列表, 取值总数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [], 0
    if case == "zero":
        return [(0, b""), (5, b""), (64, _blob([1.0]))], 1
    if case == "cancel":
        out = [(0, _blob([1e16])), (0, _blob([1.0])), (0, _blob([-1e16])),
               (2, _blob([3.0, -3.0, 2.0]))]
        return out, 6
    if case == "subnormal":
        out = [(0, _blob([5e-324, -5e-324])),
               (1, _blob([1e-322, -3e-323]))]
        return out, 4
    if case == "scale":
        out = [(0, _blob([1e150, -1e150, 5e149])),
               (1, _blob([-5e149, 1e150, -1e150])),
               (2, _blob([3e149, -1e149]))]
        return out, 8
    if case == "uniform":
        starts = [0, 128, 256, 384, 512, 640, 768, 896]
        out = [(s, _blob([rnd.uniform(-2.0, 2.0) for _ in range(128)])) for s in starts]
        return out, len(starts) * 128
    if case == "overlap":
        out = []
        for i in range(64):
            s = i * 32
            out.append((s, _blob([rnd.gauss(0.0, 1.0) for _ in range(64)])))
        return out, 64 * 64
    if case == "same":
        out = [(100, _blob([rnd.uniform(-1.0, 1.0) for _ in range(32)])) for _ in range(24)]
        return out, 24 * 32
    if case == "gap":
        out = []
        starts = (0, 5, 6, 60, 61, 190, 191, 192)
        for s in starts:
            out.append((s, _blob([rnd.uniform(-3.0, 3.0) for _ in range(rnd.randint(0, 9))])))
        return out, sum(len(b) // 8 for _s, b in out)
    if case == "bulk":
        out = []
        for i in range(512):
            s = i * 64
            out.append((s, _blob([rnd.uniform(-2.0, 2.0) for _ in range(128)])))
        return out, 512 * 128
    if case == "big":
        out = []
        for i in range(4096):
            s = i * 64
            out.append((s, _blob([rnd.gauss(0.0, 1.0) for _ in range(128)])))
        return out, 4096 * 128
    raise ValueError(case)
