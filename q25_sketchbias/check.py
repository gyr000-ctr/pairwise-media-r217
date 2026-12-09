
"""公开检查：不变量 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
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

KEYS = 384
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


def exact(items):
    """第二条参照：先按首次出现建表，再按键升序一次精确蒸馏。"""
    first = {}
    for key, val, p in items:
        if key not in first:
            first[key] = (float(val), float(p))
    if not first:
        return {"n": 0, "w_total": 0.0, "ht_mean": 0.0, "top_key": -1}
    ks = sorted(first)
    wsum = math.fsum(1.0 / first[k][1] for k in ks)
    xsum = math.fsum(first[k][0] / first[k][1] for k in ks)
    top = ks[0]
    tw = -1.0
    for k in ks:
        w = 1.0 / first[k][1]
        if w > tw:
            tw = w
            top = k
    return {"n": len(ks), "w_total": wsum, "ht_mean": xsum / wsum, "top_key": top}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("n", "top_key"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("w_total", "ht_mean"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def both(items, tag):
    verify(core.summarize(iter(items)), exact(items), tag + "/逐键重算")
    verify(core.summarize(iter(items)), witness.summarize(iter(items)), tag + "/只读参照")


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def main():
    # 一、功能：等概率 / 概率悬殊到 1e-6 / 单条 / 同键重复 / 全键各一次
    for case in ("uniform", "skew", "single", "dup", "wide", "tiny"):
        it, _k = cases.items(case, 7)
        both(it, case)
    verify(core.summarize(iter([])),
           {"n": 0, "w_total": 0.0, "ht_mean": 0.0, "top_key": -1}, "空输入")

    # 二、不变量：同一流重复三轮、以及重复项任意交织，统计量不变
    base, _k = cases.items("dup", 9)
    exp = exact(base)
    once = core.summarize(iter(base))
    for _ in range(3):
        verify(core.summarize(iter(base + base + base)), exp, "重复三轮")
    rnd = random.Random(4)
    order = [base[i] for i in range(len(base))]
    tail = [base[i] for i in range(1, 60)]
    rnd.shuffle(tail)
    verify(core.summarize(iter(order + tail + tail)), exp, "重复项交织")
    if core.summarize(iter(list(reversed(base))))["n"] != once["n"]:
        fail("逆序后不同键数变了")

    # 三、精度：1e150 尺度混排与 1e16 近抵消
    for case in ("scale", "cancel"):
        both(cases.items(case, 9)[0], case)

    # 四、边界与畸形：逐类唯一错误编号，之后仍可继续
    good = cases.items("uniform", 5)[0]
    bad = [
        (40004, [(384, 1.0, 1.0)]),
        (40004, [(-1, 1.0, 1.0)]),
        (40002, [(0, 1.0, float("nan"))]),
        (40001, [(0, 1.0, 0.0)]),
        (40001, [(0, 1.0, -0.5)]),
        (40001, [(0, 1.0, 1.5)]),
        (40003, [(0, float("nan"), 1.0)]),
        (40003, [(0, float("inf"), 1.0)]),
        (40003, [(0, float("-inf"), 1.0)]),
    ]
    for code, stream in bad:
        try:
            core.summarize(iter(stream))
            fail("畸形上报 %d 未报错" % code)
        except ValueError as e:
            if not e.args or e.args[0] != code:
                fail("畸形上报错误码 %r 期望 %d" % (e.args[:1], code))
        except Exception as e:  # noqa: BLE001
            fail("畸形上报抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    both(good, "坏输入之后复算")

    # 五、资源：约 4 KB / 1 MB / 4 MB 三档，新增内存峰值与统计表复用
    core.reset_stats()
    for name, n in (("4KB", 170), ("1MB", 43690), ("4MB", 174762)):
        _r, peak = peak_of(lambda: core.summarize(cases.gen_items(n)))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
    st = core.stats()
    if st.get("alloc", 0) != 0:
        fail("统计表被新增分配了 %d 次（跨调用不复用）" % st["alloc"])

    # 六、性能：与只读参照比吞吐（同键大量重复），且规模放大 10 倍后下降不超过 10%
    bulk, _k = cases.items("bulk", 12)
    tb, tn = best_pair(lambda: witness.summarize(iter(bulk)),
                       lambda: core.summarize(iter(bulk)))
    got = core.summarize(iter(bulk))
    verify(got, witness.summarize(iter(bulk)), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    small, _k = cases.items("bulk", 21, 8192)
    big, _k = cases.items("bulk", 22, 81920)

    core.summarize(iter(small))
    core.summarize(iter(big))
    t_small, t_big = per_unit_pair(lambda: core.summarize(iter(small)),
                                   lambda: core.summarize(iter(big)),
                                   len(small), len(big))
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每条耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 七、稳定性：连续 50 轮结果一致、无新增分配、峰值不增长
    stable, _k = cases.items("skew", 31)
    exp = exact(stable)
    _r, pk1 = peak_of(lambda: core.summarize(iter(stable)))
    for _ in range(50):
        verify(core.summarize(iter(stable)), exp, "重复轮次")
    _r, pk2 = peak_of(lambda: core.summarize(iter(stable)))
    if pk2 > pk1 + 1024:
        fail("连续调用后峰值从 %d 涨到 %d 字节" % (pk1, pk2))

    # 八、并发：8 线程结果与单线程一致
    docs = []
    for case in ("uniform", "skew", "dup", "wide"):
        it, _k = cases.items(case, 41)
        docs.append((it, exact(it)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                it, exp = docs[(k + r) % len(docs)]
                verify(core.summarize(iter(it)), exp, "并发%d" % k)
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
    for it, exp in docs:
        verify(core.summarize(iter(it)), exp, "并发后复算")

    # 九、工具链
    import bench
    bench.main()
    print("OK sketchbias")
    sys.exit(0)


if __name__ == "__main__":
    main()
