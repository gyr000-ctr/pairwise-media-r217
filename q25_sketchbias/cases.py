
"""上报流构造（按种子生成；验收侧另有未公开的畸形构造）。

一条上报是 (键, 取值, 包含概率)，键取值 0..383。
"""
import random

KEYS = 384
PUBLIC = ("uniform", "skew", "single", "dup", "wide", "bulk",
          "scale", "cancel", "tiny", "empty")


def items(case="uniform", seed=7, n=None):
    """返回 (上报列表, 不同键个数)。"""
    rnd = random.Random(seed)
    if case == "empty":
        return [], 0
    if case == "single":
        return [(17, 3.5, 0.125)], 1
    if case == "scale":
        return [(0, 1e150, 1.0), (1, -1e150, 1.0), (2, 5e149, 0.5),
                (3, -5e149, 0.25)], 4
    if case == "cancel":
        return [(0, 1e16, 1.0), (1, -1e16, 1.0), (2, 1.0, 1.0),
                (3, -2.0, 1.0)], 4
    if case == "dup":
        out = [(i % 5, float(i), 0.5) for i in range(300)]
        out.append((0, 1e6, 0.5))
        return out, 5
    if case == "wide":
        out = [(k, float(k) * 0.5, 1.0 / (1.0 + k % 7)) for k in range(KEYS)]
        return out, KEYS
    if case == "tiny":
        return [(2, 1.0, 0.5), (2, 1e9, 0.5), (3, -1.0, 0.25)], 2
    probs = (1e-6, 1e-4, 0.01, 0.25, 1.0)
    if case == "uniform":
        size = n or 4000
        out = [(i % 97, rnd.uniform(-10.0, 10.0), 1.0) for i in range(size)]
        return out, min(97, size)
    if case == "skew":
        size = n or 4000
        out = [(i % 211, rnd.uniform(-5.0, 5.0), probs[i % 5]) for i in range(size)]
        return out, min(211, size)
    if case == "bulk":
        size = n or 8192
        out = [(i % KEYS, rnd.gauss(0.0, 1.0), probs[i % 5]) for i in range(size)]
        return out, min(KEYS, size)
    if case == "big":
        size = n or 174762
        out = [(i % KEYS, rnd.uniform(-1.0, 1.0), probs[(i // 7) % 5]) for i in range(size)]
        return out, min(KEYS, size)
    raise ValueError(case)


def gen_items(n, seed=5):
    """同分布的一次性流（大档位用，避免一次铺满内存）。"""
    rnd = random.Random(seed)
    probs = (1e-6, 1e-4, 0.01, 0.25, 1.0)
    i = 0
    while i < n:
        yield (i % KEYS, rnd.uniform(-1.0, 1.0), probs[(i // 7) % 5])
        i += 1
