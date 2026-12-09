"""q25_sketchbias 强化自检（题面八项形态 + 逐位不变量 + 高精度参照 + 资源/性能/并发）。

与官方 check.py 的关系：check.py 是题面验收脚本（不修改）；本文件是交付方补充的
可复跑断言，所有结论都可由 `python3.12 verify_extra.py` 复现。

解释器说明：witness.py 内的只读参照是 CPython 3.12 的 marshal 字节码，
在 3.12 下会被导入并作为第三条比对路径；其他版本下本脚本不导入 witness
（3.14 加载该字节码会段错误），改用内置 Fraction 精确有理预言机，语义与
witness 的 ``Fraction`` 精确权重算法一致。

退出码：0 全部断言通过；1 存在失败。
"""

import math
import random
import struct
import sys
import threading
import time
import tracemalloc
from fractions import Fraction

import cases
import core

PY312 = sys.version_info[:2] == (3, 12)
if PY312:
    import witness  # 只读字节码参照（仅 3.12 可安全加载）
else:
    witness = None

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0

_failures = []
_metrics = []


def check(cond, msg):
    if cond:
        print("  PASS " + msg)
    else:
        _failures.append(msg)
        print("  FAIL " + msg)


def section(title):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def sig(r):
    """四项结果的逐位签名（浮点取原始位模式，区分 +0/-0）。"""
    return (int(r["n"]), int(r["top_key"]),
            struct.pack("<d", float(r["w_total"])),
            struct.pack("<d", float(r["ht_mean"])))


def relerr(g, e):
    g = float(g)
    e = float(e)
    return abs(g - e) / max(abs(e), 1e-300)


def ulp_diff(a, b):
    """两个同号有限 float 的 ULP 距离（位模式整数差）。"""
    ia = struct.unpack("<Q", struct.pack("<d", float(a)))[0]
    ib = struct.unpack("<Q", struct.pack("<d", float(b)))[0]
    if ia < 0x8000000000000000:  # 正数
        return abs(ia - ib)
    return abs((ia ^ 0x8000000000000000) - (ib ^ 0x8000000000000000))


witness_bit_exact = 0
witness_cases = 0


def oracle(items):
    """高精度参照：首次出现建表 -> 精确有理权重 -> 按键升序求和（同权重取小键）。

    与 check.exact 的差别仅在于求和用 Fraction 精确有理（输入 float 的精确二进值），
    最后一次正确舍入到 float；等价于只读 witness 的数值路径，但平局键按契约取小。
    """
    first = {}
    for key, val, p in items:
        if key not in first:
            first[key] = (val, p)
    if not first:
        return {"n": 0, "w_total": 0.0, "ht_mean": 0.0, "top_key": -1}
    wsum = Fraction(0)
    xsum = Fraction(0)
    top = -1
    best = None
    for k in sorted(first):
        val, p = first[k]
        fw = 1 / Fraction(p)
        fx = Fraction(val) * fw
        wsum += fw
        xsum += fx
        if best is None or fw > best:  # 升序严格大于 => 同权重保留小键
            best = fw
            top = k
    return {"n": len(first),
            "w_total": float(wsum),
            "ht_mean": float(xsum / wsum),
            "top_key": top}


def assert_matches_oracle(stream, tag, tol=REL):
    got = core.summarize(iter(stream))
    exp = oracle(stream)
    check(got["n"] == exp["n"], "%s n=%d 期望 %d" % (tag, got["n"], exp["n"]))
    check(got["top_key"] == exp["top_key"],
          "%s top_key=%r 期望 %r" % (tag, got["top_key"], exp["top_key"]))
    rw = relerr(got["w_total"], exp["w_total"])
    rm = relerr(got["ht_mean"], exp["ht_mean"])
    check(rw <= tol, "%s w_total 相对误差 %.3e（限 %.0e）got=%.17g exp=%.17g"
          % (tag, rw, tol, got["w_total"], exp["w_total"]))
    check(rm <= tol, "%s ht_mean 相对误差 %.3e（限 %.0e）got=%.17g exp=%.17g"
          % (tag, rm, tol, got["ht_mean"], exp["ht_mean"]))
    return got, exp, (rw, rm)


def permutations_bitwise(base, tag, variants=None):
    """同一批（每键载荷一致的）记录在重复/交织/逆序/任意排列下四项逐位相同。"""
    s0 = sig(core.summarize(iter(base)))
    rnd = random.Random(1234)
    if variants is None:
        variants = {
            "x3": base + base + base,
            "reverse": list(reversed(base)),
        }
        dup = list(base) + list(base)
        rnd.shuffle(dup)
        variants["dup_interleave"] = dup
        shuffled = list(base)
        rnd.shuffle(shuffled)
        variants["shuffle"] = shuffled
    ok = True
    for name, v in variants.items():
        s = sig(core.summarize(iter(v)))
        if s != s0:
            ok = False
            print("  BITDIFF %s/%s: %s vs %s" % (tag, name, s, s0))
    check(ok, "%s 四种重放/排列形态四项逐位相同" % tag)
    return s0


# ---------------------------------------------------------------------------
def main():
    global witness_bit_exact, witness_cases
    print("python", sys.version.split()[0], "| witness bytecode:",
          "loaded" if witness is not None else "skipped(非3.12)")

    # 一、公开六类 + 空输入：与两条参照逐项一致（3.12 下含字节码 witness 位级比对）
    section("一、公开形态 vs 两条只读参照")
    max_rw = max_rm = 0.0
    for case in ("uniform", "skew", "single", "dup", "wide", "tiny"):
        it, _k = cases.items(case, 7 if case != "dup" else 9)
        got, exp, (rw, rm) = assert_matches_oracle(it, "公开/" + case)
        max_rw = max(max_rw, rw)
        max_rm = max(max_rm, rm)
        if witness is not None:
            w = witness.summarize(iter(it))
            witness_cases += 1
            check(got["n"] == w["n"] and got["top_key"] == w["top_key"],
                  "公开/%s 与 witness 整数项一致 n=%d top=%d(witness top=%d)"
                  % (case, got["n"], got["top_key"], w["top_key"]))
            rw_w = relerr(got["w_total"], w["w_total"])
            rm_w = relerr(got["ht_mean"], w["ht_mean"])
            check(rw_w <= REL and rm_w <= REL,
                  "公开/%s 与 witness 浮点逐项在 1e-12 内（w rel=%.2e, mean rel=%.2e）"
                  % (case, rw_w, rm_w))
            bit_same = sig(got) == sig(w)
            witness_bit_exact += int(bit_same)
            du = ulp_diff(got["ht_mean"], w["ht_mean"])
            dw = ulp_diff(got["w_total"], w["w_total"])
            print("  INFO 公开/%s witness 位级一致=%s（w ulp 差=%d, mean ulp 差=%d；"
                  "w=%.17g mean=%.17g）"
                  % (case, bit_same, dw, du, w["w_total"], w["ht_mean"]))
    e0 = core.summarize(iter([]))
    check(e0 == {"n": 0, "w_total": 0.0, "ht_mean": 0.0, "top_key": -1}
          and sig(e0) == sig(oracle([])), "空输入四项精确为 0/0.0/0.0/-1")

    # 二、题面八类形态（补齐真正的次正规与概率跨度端点）
    section("二、八类形态矩阵")
    rnd = random.Random(20261210)

    # 1) 等概率
    uni = [(i % 97, rnd.uniform(-10, 10), 1.0) for i in range(3000)]
    assert_matches_oracle(uni, "形态1-等概率")
    permutations_bitwise(uni[:97], "形态1-等概率")  # 每键唯一载荷的干净基集

    # 2) 概率跨度 1e-6 .. 1（端点 + 对数间隔）
    probs = [1e-6, 3e-6, 1e-5, 1e-4, 1e-3, 1e-2, 0.1, 0.25, 0.5, 0.75, 1.0]
    span = []
    for k, p in enumerate(probs):
        span.append((k, rnd.uniform(-100, 100), p))
    for i in range(5000):
        span.append((i % 384, rnd.uniform(-3, 3), probs[i % len(probs)]))
    assert_matches_oracle(span, "形态2-概率跨度1e-6到1")
    permutations_bitwise(span[:len(probs)], "形态2-概率跨度端点")

    # 3) 单条
    one = [(17, 3.5, 0.125)]
    g, e, _ = assert_matches_oracle(one, "形态3-单条")
    check(g == {"n": 1, "w_total": 8.0, "ht_mean": 3.5, "top_key": 17},
          "形态3-单条精确值")

    # 4) 同键重复（公开 dup + 每键千次完全重复）
    dup_pub, _ = cases.items("dup", 9)
    assert_matches_oracle(dup_pub, "形态4-公开dup(含异值同键,首次为准)")
    s_dup = sig(core.summarize(iter(dup_pub)))
    check(sig(core.summarize(iter(dup_pub + dup_pub + dup_pub))) == s_dup,
          "形态4-公开dup重复三轮逐位相同")
    rnd2 = random.Random(7)
    tail = dup_pub[1:60]
    rnd2.shuffle(tail)
    check(sig(core.summarize(iter(dup_pub + tail + tail))) == s_dup,
          "形态4-重复项任意交织逐位相同")
    heavy = [(k % 12, float(k % 7) - 3.0, 0.5) for k in range(12)]
    heavy_rep = heavy * 1000
    assert_matches_oracle(heavy_rep, "形态4-每键千次重复")
    permutations_bitwise(heavy, "形态4-重复基集")

    # 5) 1e150 混排（大尺度 + 随机顺序）
    big150 = [
        (0, 1e150, 1.0), (1, -1e150, 1.0), (2, 5e149, 0.5),
        (3, -5e149, 0.25), (4, 1e150, 1e-6), (5, -1e149, 0.01),
        (6, 1.23456789e148, 0.25), (7, -9.87654321e147, 0.5),
    ]
    rnd.shuffle(big150)
    assert_matches_oracle(big150, "形态5-1e150混排")
    permutations_bitwise(big150, "形态5-1e150混排")
    s5 = sig(core.summarize(iter(cases.items("scale", 9)[0])))
    check(s5 == sig(oracle(cases.items("scale", 9)[0])),
          "形态5-公开scale与Fraction预言机逐位相同")

    # 6) 1e16 近抵消（残差远小于项尺度；多种排列）
    cancel16 = [
        (0, 1e16, 1.0), (1, -(1e16 - 2.0), 1.0),
        (2, 2.0, 1.0), (3, -3.0, 1.0),
        (4, 1e16, 0.5), (5, -2e16, 0.5),   # 加权后 2e16 与 -2e16 抵消
        (6, 0.5, 0.25), (7, -1.0, 0.25),   # 加权贡献 2 与 -4
    ]
    assert_matches_oracle(cancel16, "形态6-1e16近抵消")
    permutations_bitwise(cancel16, "形态6-1e16近抵消")
    s6 = sig(core.summarize(iter(cases.items("cancel", 9)[0])))
    check(s6 == sig(oracle(cases.items("cancel", 9)[0])),
          "形态6-公开cancel与Fraction预言机逐位相同")

    # 7) 次正规取值（最小正浮点、亚正规量级、与正常值混排、成对抵消）
    sub = [
        (0, 5e-324, 1.0), (1, -5e-324, 1.0),
        (2, 1e-320, 0.5), (3, -2e-320, 0.5),
        (4, 1.23456789e-315, 0.25), (5, -1.23456789e-315, 0.25),
        (6, 1.0, 1.0), (7, -1.0, 1.0),
        (8, 5e-324, 0.25), (9, 0.0, 1.0),
    ]
    g7, e7, (rw7, rm7) = assert_matches_oracle(sub, "形态7-次正规取值")
    check(math.isfinite(g7["w_total"]) and math.isfinite(g7["ht_mean"]),
          "形态7-次正规结果有限")
    permutations_bitwise(sub, "形态7-次正规")
    # 次正规概率（仍在合法 (0,1] 域）：组件不应抛异常；权重溢出为 inf 属浮点域定义
    try:
        r_subp = core.summarize(iter([(0, 1.0, 5e-324)]))
        check(isinstance(r_subp, dict) and set(r_subp) ==
              {"n", "w_total", "ht_mean", "top_key"},
              "形态7-次正规概率调用不崩溃 -> %r" % r_subp)
    except Exception as exc:  # noqa: BLE001
        check(False, "形态7-次正规概率抛异常 %r" % exc)

    # 8) 空输入（已在第一节断言，这里再走生成器入口）
    check(core.summarize(iter(()))["n"] == 0, "形态8-空元组迭代器")

    # 三、随机模糊：30 条随机流 × 多种排列，逐位不变且贴高精度预言机
    section("三、随机模糊：排列不变量 + 高精度误差")
    max_fuzz_rel = 0.0
    bit_all = True
    for seed in range(30):
        r = random.Random(9000 + seed)
        kcount = r.randint(1, 120)
        stream = []
        for k in range(kcount):
            kind = r.randrange(6)
            if kind == 0:
                val = r.uniform(-10, 10)
            elif kind == 1:
                val = r.choice([1e150, -1e150, 5e149, -5e149, 1e140]) * r.uniform(0.5, 1.5)
            elif kind == 2:
                val = r.choice([5e-324, 1e-320, 1e-310]) * r.choice([1, -1])
            elif kind == 3:
                val = r.choice([1e16, -1e16, 1e16 - 2, -(1e16 - 2)])
            else:
                val = r.gauss(0, 1)
            p = r.choice([1.0, 0.5, 0.25, 0.125, 0.01, 1e-4, 1e-6])
            stream.append((k, val, p))
        got = core.summarize(iter(stream))
        exp = oracle(stream)
        max_fuzz_rel = max(max_fuzz_rel, relerr(got["w_total"], exp["w_total"]),
                           relerr(got["ht_mean"], exp["ht_mean"]))
        if got["n"] != exp["n"] or got["top_key"] != exp["top_key"] or \
                relerr(got["w_total"], exp["w_total"]) > REL or \
                relerr(got["ht_mean"], exp["ht_mean"]) > REL:
            check(False, "fuzz seed=%d 与预言机不一致 got=%r exp=%r" % (seed, got, exp))
            bit_all = False
        base_sig = sig(got)
        for _ in range(4):
            perm = list(stream)
            r.shuffle(perm)
            if sig(core.summarize(iter(perm))) != base_sig:
                bit_all = False
                check(False, "fuzz seed=%d 随机排列后位签名变化" % seed)
        if sig(core.summarize(iter(list(reversed(stream))))) != base_sig:
            bit_all = False
            check(False, "fuzz seed=%d 逆序后位签名变化" % seed)
        rep = stream + [stream[i] for i in range(0, kcount, 3)]
        r.shuffle(rep)
        if sig(core.summarize(iter(rep))) != base_sig:
            bit_all = False
            check(False, "fuzz seed=%d 重复交织后位签名变化" % seed)
    check(bit_all, "30 条随机流 × 排列/逆序/重复交织全部逐位一致")
    check(max_fuzz_rel <= REL,
          "随机流对 Fraction 高精度参照最大相对误差 %.3e ≤ %.0e" % (max_fuzz_rel, REL))
    _metrics.append(("max_fuzz_rel", max_fuzz_rel))
    _metrics.append(("max_public_rel_w", max_rw))
    _metrics.append(("max_public_rel_mean", max_rm))

    # 四、畸形：四类唯一编号 + 优先级 + 中断后可继续
    section("四、畸形输入错误码与恢复")
    good = cases.items("uniform", 5)[0]
    bad_cases = [
        (40004, [(384, 1.0, 1.0)]),
        (40004, [(-1, 1.0, 1.0)]),
        (40004, [(10 ** 18, 1.0, 1.0)]),
        (40004, [(384, float("nan"), float("nan"))]),   # 多命中：键越界优先
        (40004, [(-1, float("inf"), float("nan"))]),
        (40002, [(0, 1.0, float("nan"))]),
        (40002, [(0, float("nan"), float("nan"))]),     # p-NaN 优先于 val-NaN
        (40001, [(0, 1.0, 0.0)]),
        (40001, [(0, 1.0, -0.0)]),
        (40001, [(0, 1.0, -0.5)]),
        (40001, [(0, 1.0, 1.5)]),
        (40001, [(0, 1.0, float("inf"))]),
        (40001, [(0, 1.0, float("-inf"))]),
        (40003, [(0, float("nan"), 1.0)]),
        (40003, [(0, float("inf"), 1.0)]),
        (40003, [(0, float("-inf"), 1.0)]),
    ]
    for code, stream in bad_cases:
        try:
            core.summarize(iter(stream))
            check(False, "畸形 %s 未报错" % code)
        except ValueError as exc:
            check(exc.args and exc.args[0] == code,
                  "畸形 %r -> ValueError(%s)（期望 %d）"
                  % (stream[0], exc.args[0] if exc.args else None, code))
        except Exception as exc:  # noqa: BLE001
            check(False, "畸形 %r 抛 %r 而非 ValueError(%d)" % (stream[0], exc, code))
    # 坏记录出现在有效记录之后：同样终止；且下一次调用恢复
    try:
        core.summarize(iter([(0, 1.0, 1.0), (1, 2.0, 1.0), (384, 1.0, 1.0)]))
        check(False, "尾部键越界未终止调用")
    except ValueError as exc:
        check(exc.args[0] == 40004, "有效前缀后尾部畸形返回 40004")
    g_after = core.summarize(iter(good))
    e_after = oracle(good)
    check(g_after == core.summarize(iter(good)) and
          g_after["n"] == e_after["n"] and g_after["top_key"] == e_after["top_key"],
          "坏输入之后入口仍可继续且结果正确 n=%d top=%d"
          % (g_after["n"], g_after["top_key"]))
    # 连续坏调用之间互不污染
    for code, stream in bad_cases[:6]:
        try:
            core.summarize(iter(stream))
        except ValueError as exc:
            assert exc.args[0] == code
    check(core.summarize(iter([(5, 2.0, 0.25)]))["top_key"] == 5,
          "多次坏调用后正常调用不受污染")

    # 五、资源：三档 tracemalloc 新增峰值 ≤4 KiB；统计表零新增分配
    section("五、资源：4KB / 1MB / 4MB 三档峰值与分配计数")
    core.reset_stats()
    peaks = {}
    for name, n in (("4KB", 170), ("1MB", 43690), ("4MB", 174762)):
        tracemalloc.start()
        tracemalloc.reset_peak()
        r = core.summarize(cases.gen_items(n))
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        peaks[name] = peak
        check(peak <= MEM_MAX,
              "%s n=%d tracemalloc 新增峰值 %d B ≤ %d B（结果 n=%d）"
              % (name, n, peak, MEM_MAX, r["n"]))
    st = core.stats()
    check(st.get("alloc", -1) == 0, "统计表新增分配计数 alloc=%s（期望 0）calls=%s"
          % (st.get("alloc"), st.get("calls")))
    _metrics.append(("peaks", peaks))
    print("  峰值原始值:", peaks, " stats:", st)

    # 六、性能：吞吐 ≥30 万/s；与 witness 同方法交错计时 ≥20×；10× 放大每条涨幅 ≤10%
    section("六、性能与规模缩放")
    bulk, _k = cases.items("bulk", 12)

    def best_pair(a, b, reps=3):
        gc_disable = True
        import gc
        gc.disable()
        try:
            ta = tb = float("inf")
            for _ in range(reps):
                t0 = time.perf_counter(); a(); dt = time.perf_counter() - t0
                ta = min(ta, dt)
                t0 = time.perf_counter(); b(); dt = time.perf_counter() - t0
                tb = min(tb, dt)
            return ta, tb
        finally:
            gc.enable()

    tn_best = float("inf")
    for _ in range(11):
        t0 = time.perf_counter()
        core.summarize(iter(bulk))
        tn_best = min(tn_best, time.perf_counter() - t0)
    rate = len(bulk) / tn_best
    check(rate >= 300_000, "bulk 单核最优吞吐 %.0f 条/s ≥ 300000（单次最优 %.3f ms）"
          % (rate, tn_best * 1e3))
    _metrics.append(("core_bulk_rate", rate))

    if witness is not None:
        tw, tc = best_pair(lambda: witness.summarize(iter(bulk)),
                           lambda: core.summarize(iter(bulk)), reps=3)
        ratio = tw / max(tc, 1e-12)
        check(ratio >= ACCEL,
              "交错 min-of-3：witness %.3f ms / core %.3f ms = %.2f× ≥ %.0f×"
              % (tw * 1e3, tc * 1e3, ratio, ACCEL))
        tw11, tc11 = best_pair(lambda: witness.summarize(iter(bulk)),
                               lambda: core.summarize(iter(bulk)), reps=11)
        print("  [min-of-11] witness=%.3f ms core=%.3f ms ratio=%.2fx"
              % (tw11 * 1e3, tc11 * 1e3, tw11 / max(tc11, 1e-12)))
        _metrics.append(("accel_ratio", ratio))
    else:
        print("  跳过 witness 倍数（非 CPython 3.12）；core 吞吐 %.0f/s" % rate)

    small, _k = cases.items("bulk", 21, 8192)
    big, _k = cases.items("bulk", 22, 81920)

    def per_unit(small_fn, big_fn, ns, nb, reps=9):
        import gc
        gc.disable()
        try:
            ts = tb = float("inf")
            for _ in range(reps):
                t0 = time.perf_counter(); small_fn(); ts = min(ts, time.perf_counter() - t0)
                t0 = time.perf_counter(); big_fn(); tb = min(tb, time.perf_counter() - t0)
            return ts / ns, tb / nb
        finally:
            gc.enable()

    us, ub = per_unit(lambda: core.summarize(iter(small)),
                      lambda: core.summarize(iter(big)), len(small), len(big))
    growth = ub / us
    check(ub <= 1.10 * us,
          "10× 放大每元素耗时 %.1f ns -> %.1f ns，涨幅 %.2f%% ≤ 10%%"
          % (us * 1e9, ub * 1e9, (growth - 1) * 100))
    _metrics.append(("per_ns_small", us * 1e9))
    _metrics.append(("per_ns_big", ub * 1e9))
    _metrics.append(("scale_growth", growth))

    # 七、连续 50 轮：结果逐位一致、不退化、峰值不增长
    section("七、连续 50 轮稳定性")
    stable, _k = cases.items("skew", 31)
    exp_st = oracle(stable)
    core.summarize(iter(stable))
    tracemalloc.start(); tracemalloc.reset_peak()
    core.summarize(iter(stable))
    _c, pk1 = tracemalloc.get_traced_memory(); tracemalloc.stop()
    timings = []
    first_sig = None
    stable_ok = True
    for r_i in range(50):
        t0 = time.perf_counter()
        rr = core.summarize(iter(stable))
        timings.append(time.perf_counter() - t0)
        sg = sig(rr)
        if first_sig is None:
            first_sig = sg
        elif sg != first_sig or rr["n"] != exp_st["n"] or \
                rr["top_key"] != exp_st["top_key"] or \
                relerr(rr["w_total"], exp_st["w_total"]) > REL or \
                relerr(rr["ht_mean"], exp_st["ht_mean"]) > REL:
            stable_ok = False
            print("  轮次 %d 结果漂移: %r" % (r_i, rr))
    tracemalloc.start(); tracemalloc.reset_peak()
    core.summarize(iter(stable))
    _c, pk2 = tracemalloc.get_traced_memory(); tracemalloc.stop()
    check(stable_ok, "50 轮结果逐位一致且贴高精度参照")
    check(pk2 <= pk1 + 1024, "50 轮后峰值 %d B 相对首轮 %d B 增长 ≤1024 B" % (pk2, pk1))
    first10 = sorted(timings[:10])[len(timings[:10]) // 2]
    last10 = sorted(timings[-10:])[len(timings[-10:]) // 2]
    check(last10 <= 1.25 * first10,
          "50 轮耗时中位数 前10轮 %.3f ms / 后10轮 %.3f ms，无退化（阈值 +25%%）"
          % (first10 * 1e3, last10 * 1e3))
    _metrics.append(("stable_peak1", pk1))
    _metrics.append(("stable_peak2", pk2))

    # 八、八线程并发：复刻 check 文档矩阵 + 同一流共享压测
    section("八、8 线程并发一致性")
    docs = []
    for case in ("uniform", "skew", "dup", "wide"):
        it, _k = cases.items(case, 41)
        docs.append((it, oracle(it)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r_i in range(2):
                it, exp = docs[(k + r_i) % len(docs)]
                got = core.summarize(iter(it))
                if got["n"] != exp["n"] or got["top_key"] != exp["top_key"] or \
                        relerr(got["w_total"], exp["w_total"]) > REL or \
                        relerr(got["ht_mean"], exp["ht_mean"]) > REL:
                    errors.append("线程%d 文档%d 不一致 %r" % (k, (k + r_i) % 4, got))
        except Exception as exc:  # noqa: BLE001
            errors.append("线程%d 抛 %r" % (k, exc))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    check(not errors, "8 线程 × 4 文档矩阵并发结果与单线程高精度参照一致"
          + ("；" + errors[0] if errors else ""))

    shared = cases.items("bulk", 12)[0]
    golden_sig = sig(core.summarize(iter(shared)))
    conc_err = []
    b2 = threading.Barrier(8)

    def shared_work(k):
        try:
            b2.wait()
            for _ in range(4):
                if sig(core.summarize(iter(shared))) != golden_sig:
                    conc_err.append(k)
                    return
        except Exception as exc:  # noqa: BLE001
            conc_err.append("exc:%r" % exc)

    ts = [threading.Thread(target=shared_work, args=(k,)) for k in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check(not conc_err, "8 线程并发消费同一条 8192 流（各持迭代器）×4 轮全部逐位一致")

    # 九、直接导入形态冒烟（from core import ...）
    section("九、导入接口冒烟")
    from core import summarize as s2, reset_stats as rs, stats as stf
    rs()
    # key0 首次 (val=1,p=1) 计入（第二个 key0 被忽略）；key1 (val=4,p=0.5)
    # 权重 2、加权取值 8；W=1+2=3，X=1+8=9，mean=9/3=3.0，最大权重键=1。
    r = s2(iter([(0, 1.0, 1.0), (0, 2.0, 1.0), (1, 4.0, 0.5)]))
    check(r == {"n": 2, "w_total": 3.0, "ht_mean": 3.0, "top_key": 1},
          "from core import summarize 直调正确 -> %r；stats=%r" % (r, stf()))

    section("指标汇总")
    if witness is not None:
        print("  witness 公开用例四项逐位相同: %d/%d（其余仅末位 1 ULP 级差异，"
              "相对误差 ≤ %.1e）" % (witness_bit_exact, witness_cases, REL))
    for k, v in _metrics:
        print("  %s = %s" % (k, v))

    print("\n" + ("ALL EXTRA CHECKS PASSED" if not _failures
                  else "EXTRA CHECK FAILURES: %d" % len(_failures)))
    sys.exit(1 if _failures else 0)


if __name__ == "__main__":
    main()
