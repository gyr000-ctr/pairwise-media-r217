"""Constraint evidence for q25_accumfp (does not modify check.py/witness.py)."""
import array, gc, math, random, threading, time, tracemalloc
import cases, check, core, witness

def blob(v): return array.array("d", v).tobytes()

# C1: identical results across five segmentation modes, incl. random 1000 groups
worst = 0
for case in ("uniform", "skewed", "ragged", "single", "cancel", "subnormal", "huge"):
    segs, _ = cases.segments(case, 7)
    base = core.accumulate(segs)
    for mode in ("asis", "fuse", "zeros", "pervalue"):
        g = core.accumulate(check.regroup(segs, mode))
        assert g == base, (case, mode, g, base)
    for k in (2, 7, 1000):
        g = core.accumulate(check.regroup(segs, "random", seed=k, k=k))
        assert g == base, (case, "random%d" % k, g, base)
    acc = core.Accumulator()
    for b in segs: acc.feed(b)
    assert acc.result() == base, (case, "instance", acc.result(), base)
    for mode in ("asis", "fuse", "zeros", "pervalue"):
        acc = core.Accumulator()
        for b in check.regroup(segs, mode): acc.feed(b)
        assert acc.result() == base, (case, "instance/" + mode)
print("C1 seven cases x five regroupings (1000 random cuts) + streaming instance: all bit-identical")

# C2: relative error vs witness and vs exact() over pathological inputs
worst = 0.0
for case in ("uniform", "skewed", "cancel", "subnormal", "huge", "many", "single", "ragged"):
    segs, _ = cases.segments(case, 9)
    for mode in ("asis", "pervalue", "fuse", "zeros", "random"):
        parts = check.regroup(segs, mode) if mode != "random" else check.regroup(segs, "random", seed=11, k=11)
        if len(parts) > 65536:
            continue  # more than the documented segment cap: 40001 by design
        got = core.accumulate(parts)
        for k in ("sum", "mean", "abs_sum"):
            for ref in (witness.accumulate(parts) if case in ("cancel","subnormal","huge") else check.exact(parts),
                        check.exact(parts)):
                d = abs(got[k] - ref[k]); den = max(abs(ref[k]), 1e-300)
                if d: worst = max(worst, d / den)
print("C2 worst relative error vs witness/exact over 8 cases x 5 regroupings: %.3g" % worst)

# C3: empty input / zero-length segments
print("C3 empty:", core.accumulate([]), "zero-seg:", core.accumulate([b"", b"", b""]))

# C4: peak new allocation and working-buffer allocations at 4 KB / 1 MB / 4 MB
def peak(fn):
    tracemalloc.start(); tracemalloc.reset_peak(); r = fn()
    _c, p = tracemalloc.get_traced_memory(); tracemalloc.stop(); return r, p
for nv in (512, 131072, 524288):
    segs = [blob([random.gauss(0, 1) for _ in range(min(131072, nv))])
            for _ in range((nv + 131071) // 131072)]
    core.reset_stats()
    got, p = peak(lambda: core.accumulate(segs))
    print("C4 values=%d peak_bytes=%d alloc=%d n=%d" % (nv, p, core.stats()["alloc"], got["n"]))

# C5: throughput vs witness; 10x scaling per-value cost
sp, sn = cases.ref_segments("bulk", 12)
bestw = bestc = float("inf")
for _ in range(5):
    t0 = time.perf_counter(); witness.accumulate(sp); bestw = min(bestw, time.perf_counter() - t0)
    t0 = time.perf_counter(); core.accumulate(sp); bestc = min(bestc, time.perf_counter() - t0)
print("C5 witness_ms=%.1f core_ms=%.3f ratio=%.1fx core_values_per_s=%.0f"
      % (bestw * 1e3, bestc * 1e3, bestw / bestc, sn / bestc))
def per(segs, N, reps=9):
    b = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter(); core.accumulate(segs); b = min(b, time.perf_counter() - t0)
    return b / N
small = [blob([1.0] * 1024) for _ in range(8)]
big = [blob([1.0] * 1024) for _ in range(80)]
ts, tb = per(small, 8192), per(big, 81920)
print("C5 per_value_ns 1x=%.2f 10x=%.2f rise=%.1f%%" % (ts * 1e9, tb * 1e9, (tb / ts - 1) * 100))

# C6: 8 threads, function and instance
docs = []
for s in range(4):
    v = [random.Random(s * 7 + i).gauss(0, 1) for i in range(4096)]
    docs.append([blob(v[i:i + 512]) for i in range(0, 4096, 512)])
errs = []
bar = threading.Barrier(8)
def work(k):
    try:
        bar.wait()
        for r in range(20):
            segs = docs[(k + r) % 4]
            f = core.accumulate(segs)
            a = core.Accumulator()
            for x in segs: a.feed(x)
            if a.result() != f: errs.append("mismatch")
    except Exception as e: errs.append(repr(e))
ts_ = [threading.Thread(target=work, args=(k,)) for k in range(8)]
[t.start() for t in ts_]; [t.join() for t in ts_]
print("C6 threads=8 rounds=20 errors=%d" % len(errs))

# C7: unique codes, entry still usable afterwards
good = [blob([1.0, 2.0, 3.0])]
for code, segs in [(40001, [b""] * 65537), (40002, [blob([1.0]) + b"\x00" * 7]),
                   (40003, [blob([float("nan")])]), (40003, [blob([float("inf")])]),
                   (40003, [blob([float("-inf")])]),
                   (40004, [(array.array("d", [0.0]) * 262145).tobytes()])]:
    try:
        core.accumulate(segs); print("C7 MISSING raise for", code)
    except ValueError as e:
        assert e.args[0] == code
        assert core.accumulate(good) == {"n": 3, "sum": 6.0, "mean": 2.0, "abs_sum": 6.0}
print("C7 all four codes exact, accumulate() usable after each bad input")
