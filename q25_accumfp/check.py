
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import array
import gc
import math
import random
import sys
import threading
import time
import tracemalloc

import cases
import core
import witness

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个元素的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def exact(segs):
    """第二条参照：全量展开后一次精确蒸馏（与只读参照算法不同）。"""
    n = 0
    vals = []
    for b in segs:
        mv = memoryview(b).cast("d")
        n += len(mv)
        vals.extend(mv)
    if not n:
        return {"n": 0, "sum": 0.0, "mean": 0.0, "abs_sum": 0.0}
    s = math.fsum(vals)
    a = math.fsum(abs(v) for v in vals)
    return {"n": n, "sum": s, "mean": s / n, "abs_sum": a}


def close(a, b):
    return abs(a - b) <= REL * max(abs(b), 1e-300)


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    if got.get("n") != exp["n"]:
        fail("%s n=%r 期望 %r" % (tag, got.get("n"), exp["n"]))
    for k in ("sum", "mean", "abs_sum"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if not close(g, exp[k]):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(got, segs, tag):
    verify(got, exact(segs), tag + "/全量重算")
    verify(got, witness.accumulate(segs), tag + "/只读参照")


def sized(nvalues, per=131072, seed=3):
    rnd = random.Random(seed)
    segs = []
    left = nvalues
    while left:
        k = min(per, left)
        segs.append(array.array("d", [rnd.gauss(0.0, 1.0) for _ in range(k)]).tobytes())
        left -= k
    return segs


def regroup(segs, mode, seed=7, k=3):
    if mode == "asis":
        return list(segs)
    if mode == "fuse":
        return [b"".join(segs)]
    if mode == "zeros":
        out = []
        for i, b in enumerate(segs):
            if i % 2 == 0:
                out.append(b"")
            out.append(b)
        out.append(b"")
        return out
    if mode == "pervalue":
        out = []
        for b in segs:
            for i in range(0, len(b), 8):
                out.append(b[i:i + 8])
        return out
    if mode == "random":
        rnd = random.Random(seed)
        blob = b"".join(segs)
        m = len(blob) // 8
        cuts = sorted(rnd.sample(range(m + 1), min(k, m + 1)))
        out = []
        prev = 0
        for c in cuts:
            out.append(blob[prev * 8:c * 8])
            prev = c
        out.append(blob[prev * 8:])
        return out
    raise ValueError(mode)


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def main():
    # 一、功能：四类段流 × 五种分段方式（整块 / 融合 / 插空段 / 逐值 / 随机 1000 组）
    for case in ("uniform", "skewed", "ragged", "single"):
        segs, _n = cases.segments(case, 7)
        exp = exact(segs)
        ref = witness.accumulate(segs)
        for mode in ("asis", "fuse", "zeros", "pervalue"):
            got = core.accumulate(regroup(segs, mode))
            verify(got, exp, "%s/%s" % (case, mode))
            verify(got, ref, "%s/%s" % (case, mode))
        for k in (2, 7, 1000):
            parts = regroup(segs, "random", seed=k, k=k)
            got = core.accumulate(parts)
            verify(got, exp, "%s/random%d" % (case, k))
            verify(got, ref, "%s/random%d" % (case, k))

    # 二、空输入与零长段
    for segs in ([], [b"", b""], [b""]):
        verify(core.accumulate(segs),
               {"n": 0, "sum": 0.0, "mean": 0.0, "abs_sum": 0.0}, "空输入")

    # 三、精度：近抵消、次正规、1e150 尺度混排
    for case in ("cancel", "subnormal", "huge"):
        segs, _n = cases.segments(case, 9)
        for mode in ("asis", "pervalue", "fuse"):
            both(core.accumulate(regroup(segs, mode)), segs, "%s/%s" % (case, mode))

    # 四、边界与畸形：逐类唯一错误编号，之后同一入口仍可用
    good = sized(64, seed=5)
    base = exact(good)
    bad = [
        (40001, [b""] * 65537),
        (40002, [array.array("d", [1.0]).tobytes() + b"\x00" * 7]),
        (40003, [array.array("d", [1.0, float("nan")]).tobytes()]),
        (40003, [array.array("d", [float("inf"), 1.0]).tobytes()]),
        (40003, [array.array("d", [float("-inf")]).tobytes()]),
        (40004, [(array.array("d", [0.0]) * 262145).tobytes()]),
    ]
    for code, segs in bad:
        try:
            core.accumulate(segs)
            fail("畸形段 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形段错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形段抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(core.accumulate(good), base, "坏段之后复算")

    # 五、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与工作缓冲分配
    for nvalues in (512, 131072, 524288):
        segs = sized(nvalues, per=131072, seed=nvalues)
        core.reset_stats()
        got, peak = peak_of(lambda: core.accumulate(segs))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%d 取值下单次调用新增内存峰值 %d 字节超过 %d" % (nvalues, peak, MEM_MAX))
        if st.get("alloc", 0) != 0:
            fail("%d 取值下工作缓冲被分配了 %d 次" % (nvalues, st["alloc"]))
        if got["n"] != nvalues:
            fail("%d 取值下 n=%r" % (nvalues, got["n"]))

    # 六、性能：与只读参照比吞吐，且规模放大 10 倍后下降不超过 10%
    sp, sn = cases.ref_segments("bulk", 12)
    core.reset_stats()
    tb, tn = best_pair(lambda: witness.accumulate(sp), lambda: core.accumulate(sp))
    got = core.accumulate(sp)
    verify(got, witness.accumulate(sp), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    small = sized(8192, per=1024, seed=21)
    big = sized(81920, per=1024, seed=22)
    core.accumulate(small)
    core.accumulate(big)
    t_small, t_big = per_unit_pair(lambda: core.accumulate(small),
                                   lambda: core.accumulate(big), 8192, 81920)
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每取值耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 七、稳定性：8 线程并发结果与单线程一致，重复多轮后不退化
    docs = []
    for case in ("uniform", "skewed", "cancel", "huge"):
        segs, _n = cases.segments(case, 31)
        docs.append((segs, exact(segs)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                segs, exp = docs[(k + r) % len(docs)]
                verify(core.accumulate(segs), exp, "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for segs, exp in docs:
        verify(core.accumulate(segs), exp, "并发后复算")

    # 八、工具链
    import bench
    bench.main()
    print("OK accumfp")
    sys.exit(0)


if __name__ == "__main__":
    main()
