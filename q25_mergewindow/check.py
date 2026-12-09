
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import gc
import math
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
MAXLEN = 128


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


def exact(wins):
    """第二条参照：先按位置归集，再逐位置精确蒸馏。"""
    pos = {}
    last = -1
    for start, blob in wins:
        if start < 0:
            raise ValueError(40001)
        size = len(blob)
        if size % 8 or size // 8 > MAXLEN:
            raise ValueError(40002)
        if start < last:
            raise ValueError(40003)
        last = start
        vals = memoryview(blob).cast("d")
        for j, x in enumerate(vals):
            if x != x or math.isinf(x):
                raise ValueError(40004)
            pos.setdefault(start + j, []).append(x)
    if not pos:
        return {"covered": 0, "total": 0.0, "peak_overlap": 0}
    total = math.fsum(math.fsum(v) for _p, v in sorted(pos.items()))
    return {"covered": len(pos), "total": total,
            "peak_overlap": max(len(v) for v in pos.values())}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("covered", "peak_overlap"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    try:
        t = float(got.get("total"))
    except (TypeError, ValueError):
        fail("%s total 不是数值" % tag)
    if abs(t - exp["total"]) > REL * max(abs(exp["total"]), 1e-300):
        fail("%s total=%r 期望 %r" % (tag, t, exp["total"]))


def both(wins, tag):
    verify(core.merge(wins), exact(wins), tag + "/逐点重算")
    verify(core.merge(wins), witness.merge(wins), tag + "/只读参照")


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def main():
    # 一、功能：不重叠 / 前后重叠 / 全部重叠在同一段 / 稀疏与空洞 / 零长窗口
    for case in ("uniform", "overlap", "same", "gap", "zero"):
        wins, _n = cases.windows(case, 7)
        both(wins, case)
    if core.merge([]) != {"covered": 0, "total": 0.0, "peak_overlap": 0}:
        fail("空输入的合并结果不对")

    # 二、任意窗口组合：同一批取值按不同窗口切法合并，结果与逐点重算一致
    import array
    import random
    rnd = random.Random(3)
    vals = [rnd.uniform(-2.0, 2.0) for _ in range(256)]
    blob = array.array("d", vals).tobytes()
    for step, length in ((1, 128), (7, 64), (32, 32), (64, 16), (128, 128)):
        wins = []
        for s in range(0, 256, step):
            take = min(length, 256 - s)
            if take <= 0:
                break
            wins.append((s, blob[s * 8:(s + take) * 8]))
        both(wins, "切法%d/%d" % (step, length))

    # 三、精度：1e150 尺度混排、1e16 近抵消、次正规
    for case in ("scale", "cancel", "subnormal"):
        both(cases.windows(case, 9)[0], case)

    # 四、边界与畸形：逐类唯一错误编号，之后仍可继续
    good = cases.windows("uniform", 5)[0]
    bad = [
        (40001, [(-1, array.array("d", [1.0]).tobytes())]),
        (40002, [(0, array.array("d", [0.0]) * 129)]),
        (40002, [(0, array.array("d", [1.0]).tobytes() + b"\x00" * 3)]),
        (40003, [(10, array.array("d", [1.0]).tobytes()),
                 (9, array.array("d", [1.0]).tobytes())]),
        (40004, [(0, array.array("d", [1.0, float("nan")]).tobytes())]),
        (40004, [(0, array.array("d", [float("inf")]).tobytes())]),
        (40004, [(0, array.array("d", [float("-inf")]).tobytes())]),
    ]
    for code, wins in bad:
        try:
            core.merge(wins)
            fail("畸形窗口 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形窗口错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形窗口抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    both(good, "坏窗口之后复算")

    # 五、资源：约 4 KB / 1 MB / 4 MB 三档，新增内存峰值与缓冲复用
    for name, case, count in (("4KB", "bulk", 4), ("1MB", "big", 1024), ("4MB", "big", 4096)):
        wins, _n = cases.windows(case, 5)
        wins = wins[:count]
        core.reset_stats()
        _r, peak = peak_of(lambda: core.merge(wins))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("alloc", 0) != 0:
            fail("%s 合并缓冲被新增分配了 %d 次" % (name, st["alloc"]))

    # 六、性能：与只读参照比吞吐，且规模放大 10 倍后下降不超过 10%
    perf, _n = cases.windows("bulk", 12)
    tb, tn = best_pair(lambda: witness.merge(perf), lambda: core.merge(perf))
    got = core.merge(perf)
    verify(got, witness.merge(perf), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    unit = cases.windows("bulk", 21)[0][:8]
    span = max(s for s, _b in unit) + 128
    big = [(s + i * span, b) for i in range(10) for s, b in unit]
    n_small = sum(len(b) // 8 for _s, b in unit)
    n_big = sum(len(b) // 8 for _s, b in big)
    core.merge(unit)
    core.merge(big)
    t_small, t_big = per_unit_pair(lambda: core.merge(unit),
                                   lambda: core.merge(big), n_small, n_big)
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每个取值耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 七、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("overlap", "same", "gap", "cancel"):
        wins, _n = cases.windows(case, 41)
        docs.append((wins, exact(wins)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                wins, exp = docs[(k + r) % len(docs)]
                verify(core.merge(wins), exp, "并发%d" % k)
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
    for wins, exp in docs:
        verify(core.merge(wins), exp, "并发后复算")

    # 八、工具链
    import bench
    bench.main()
    print("OK mergewindow")
    sys.exit(0)


if __name__ == "__main__":
    main()
