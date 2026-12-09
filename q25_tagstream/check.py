
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import gc
import math
import random
import struct
import sys
import zlib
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
WIDTH = {1: 1, 2: 2, 3: 4}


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


def exact(blob):
    """第二条参照：整块顺序解析（不缓存、不跨片），只给期望值。"""
    i = 0
    L = len(blob)
    n = 0
    c1 = c2 = c3 = 0
    tag_bytes = 0
    digest = 0
    vals = []
    while i < L:
        v = blob[i]
        w = WIDTH.get(v)
        if w is None:
            raise ValueError(40001)
        if i + w + 10 > L:
            break
        for k in range(1, w):
            if blob[i + k]:
                raise ValueError(40004)
        tl = blob[i + w] | (blob[i + w + 1] << 8)
        if tl == 0 or tl > 1024:
            raise ValueError(40002)
        total = w + 10 + tl
        if i + total > L:
            break
        val = struct.unpack_from("<d", blob, i + w + 2)[0]
        if val != val or math.isinf(val):
            raise ValueError(40003)
        vals.append(val)
        n += 1
        if v == 1:
            c1 += 1
        elif v == 2:
            c2 += 1
        else:
            c3 += 1
        tag_bytes += tl
        digest ^= zlib.crc32(blob[i + w + 10:i + total])
        i += total
    return {"n": n, "by_ver": [c1, c2, c3], "tag_bytes": tag_bytes,
            "tag_digest": digest & 0xFFFFFFFF, "value_sum": math.fsum(vals)}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    if got.get("n") != exp["n"]:
        fail("%s n=%r 期望 %r" % (tag, got.get("n"), exp["n"]))
    if list(got.get("by_ver") or []) != exp["by_ver"]:
        fail("%s by_ver=%r 期望 %r" % (tag, got.get("by_ver"), exp["by_ver"]))
    for k in ("tag_bytes", "tag_digest"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    s = got.get("value_sum")
    try:
        s = float(s)
    except (TypeError, ValueError):
        fail("%s value_sum 不是数值" % tag)
    if abs(s - exp["value_sum"]) > REL * max(abs(exp["value_sum"]), 1e-300):
        fail("%s value_sum=%r 期望 %r" % (tag, s, exp["value_sum"]))


def run(parts):
    pulled = {"n": 0}

    def feed():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.parse(feed())
    if pulled["n"] > len(parts):
        fail("片段被重复消费")
    return got


def both(blob, parts, tag):
    exp = exact(blob)
    verify(run(parts), exp, tag + "/整块参照")
    verify(run(parts), witness.parse(parts), tag + "/只读参照")


def raw_frame(ver, tag, value, pad=b"\x00"):
    w = WIDTH[ver]
    return (bytes([ver]) + pad * (w - 1) + struct.pack("<H", len(tag))
            + struct.pack("<d", value) + bytes(tag))


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def main():
    # 一、功能：三种版本与混排流 × 任意切分（整块 / 逐字节 / 两字节 / 随机 1000 组）
    for case in ("v1", "v2", "v3", "mixed"):
        raw, _ev = cases.stream(case, 7)
        exp = exact(raw)
        ref = witness.parse([raw])
        verify(core.parse([raw]), exp, case + "/whole")
        verify(core.parse([raw]), ref, case + "/whole")
        for mode, k in (("byte", 0), ("pairs", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            parts = cases.split(raw, mode, seed=k, k=k)
            got = core.parse(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
            verify(got, ref, "%s/%s%d" % (case, mode, k))

    # 二、版本矩阵：同一实例连续处理三种版本，切换后状态复位
    for case in ("v1", "v3", "v2", "mixed", "numeric"):
        raw, _ev = cases.stream(case, 13)
        verify(core.parse(cases.split(raw, "whole")), exact(raw), case + "/连续1")
        verify(core.parse(cases.split(raw, "byte")), exact(raw), case + "/连续2")

    # 三、任意切分等价：短流枚举全部两个切点（切点落在版本、填充、长度、取值、标签中间）
    raw, _ev = cases.stream("tiny", 19)
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(core.parse([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 四、精度：极端尺度、近抵消、次正规
    raw, _ev = cases.stream("numeric", 9)
    for mode in ("whole", "byte", "random"):
        parts = cases.split(raw, mode, seed=3, k=4)
        verify(core.parse(parts), exact(raw), "numeric/" + mode)
        verify(core.parse(parts), witness.parse(parts), "numeric/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏流之后仍可继续
    good = cases.stream("tiny", 5)[0]
    bad = [
        (40001, raw_frame(1, b"a", 1.0)[:0] + b"\x07"),
        (40001, b"\x00" + raw_frame(1, b"a", 1.0)[1:]),
        (40001, b"\x04\x00\x00\x00"),
        (40002, bytes([1, 0, 0x00, 0x00]) + struct.pack("<d", 1.0)),
        (40002, bytes([1, 0x01, 0x04]) + b"\x00" * 8 + b"t" * 1025),
        (40003, raw_frame(2, b"t", float("nan"))),
        (40003, raw_frame(3, b"t", float("inf"))),
        (40003, raw_frame(1, b"t", float("-inf"))),
        (40004, raw_frame(2, b"t", 1.0, pad=b"\x01")),
        (40004, raw_frame(3, b"t", 1.0, pad=b"\x00\x00\xff")),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.parse(parts)
                fail("畸形帧 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形帧错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形帧抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(core.parse(cases.split(good, "byte")), exact(good), "坏帧之后复算")

    # 六、尾部截断：任意前缀都只丢弃尾部残帧，不报错
    raw, _ev = cases.stream("mixed", 21)
    for cut in (0, 1, 2, 5, 11, 13, 17, len(raw) - 1, len(raw)):
        verify(core.parse([raw[:cut]]), exact(raw[:cut]), "截断%d" % cut)

    # 七、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与暂存峰值
    tiny_raw = cases.stream("v1", 3)[0][:4096]
    mid = cases.stream("bulk", 4)[0][:1 << 20]
    bulk = cases.stream("huge", 5)[0][:4 << 20]
    for name, blob in (("4KB", tiny_raw), ("1MB", mid), ("4MB", bulk)):
        core.reset_stats()
        got, peak = peak_of(lambda: core.parse([blob]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("staging", 0) > MEM_MAX:
            fail("%s 暂存峰值 %d 字节超过 %d" % (name, st["staging"], MEM_MAX))
        if st.get("bytes", 0) != len(blob):
            fail("%s 已消费字节 %r != %d" % (name, st.get("bytes"), len(blob)))
        if st.get("frames", 0) != got["n"]:
            fail("%s 帧计数与自报不一致" % name)

    # 八、性能：与只读参照比吞吐，且规模放大 10 倍后下降不超过 10%
    raw8 = b"".join(cases.frame(1, bytes([i & 0xFF]) * 1024, 0.5) for i in range(80))
    raw80 = b"".join(cases.frame(1, bytes([i & 0xFF]) * 1024, 0.5) for i in range(800))
    exp8 = exact(raw8)
    parts8 = cases.split(raw8, "whole")
    tb, tn = best_pair(lambda: witness.parse(parts8), lambda: core.parse(parts8))
    got = core.parse(parts8)
    verify(got, exp8, "性能档")
    verify(got, witness.parse(parts8), "性能档")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))

    core.parse([raw8])
    core.parse([raw80])
    t_small, t_big = per_unit_pair(lambda: core.parse([raw8]),
                                   lambda: core.parse([raw80]), len(raw8), len(raw80))
    if t_big > (1.0 + DROP) * t_small:
        fail("规模放大 10 倍后每字节耗时从 %.2f ns 涨到 %.2f ns（超过 %.0f%%）"
             % (t_small * 1e9, t_big * 1e9, DROP * 100))

    # 九、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("v1", "v2", "v3", "mixed"):
        raw, _ev = cases.stream(case, 41)
        docs.append((raw, exact(raw)))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                verify(core.parse(cases.split(raw, "random", seed=k + 1, k=7)), exp,
                       "并发%d" % k)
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
    for raw, exp in docs:
        verify(core.parse(cases.split(raw, "byte")), exp, "并发后复算")

    # 十、工具链
    import bench
    bench.main()
    print("OK tagstream")
    sys.exit(0)


if __name__ == "__main__":
    main()
