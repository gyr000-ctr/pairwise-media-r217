
"""段流构造（按种子生成；验收侧另有未公开的病态构造）。

一个段是一段字节：每 8 字节为本机小端双精度取值；段可以是零字节。
"""
import array
import os
import random

PUBLIC = ("uniform", "skewed", "many", "single", "ragged",
          "cancel", "subnormal", "huge", "bulk", "empty")

if os.sys.byteorder != "little":  # 语料与入口都按本机字节序解释
    raise RuntimeError("本机不是小端")


def _blob(vals):
    return array.array("d", vals).tobytes()


def segments(case="uniform", seed=7):
    """返回 (段列表, 取值总数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [], 0
    if case == "cancel":
        segs = [_blob([1e16, 1.0, -1e16]),
                _blob([3.0, 1e16, -1e16, 1e-16]),
                _blob([1e16, -1e16, 2.0])]
        return segs, 10
    if case == "subnormal":
        segs = [_blob([5e-324, -5e-324, 1e-322]), _blob([-3e-323, 5e-324])]
        return segs, 5
    if case == "huge":
        segs = [_blob([1e150, -1e150, 5e149]),
                _blob([-5e149, 1e150, -1e150]),
                _blob([3e149, -1e149])]
        return segs, 8
    if case == "single":
        sizes = [4096]
    elif case == "uniform":
        sizes = [512] * 8
    elif case == "skewed":
        sizes = [1024] * 16
    elif case == "many":
        sizes = [64] * 2048
    elif case == "ragged":
        sizes = [0, 1, 7, 64, 0, 513, 2]
    elif case == "bulk":
        sizes = [8192] * 8
    else:
        raise ValueError(case)
    segs = []
    for size in sizes:
        if case == "uniform":
            vals = [rnd.gauss(0.0, 1.0) for _ in range(size)]
        elif case == "ragged":
            vals = [rnd.uniform(-3.0, 3.0) for _ in range(size)]
        else:
            vals = [rnd.gauss(0.0, 1.0) * 10.0 ** rnd.choice((0, 50, 100, 150, -50, -150))
                    for _ in range(size)]
        segs.append(_blob(vals))
    return segs, sum(sizes)


def ref_segments(case="bulk", seed=12):
    """同一份段（只给 bench 与规模档使用）。"""
    return segments(case, seed)
