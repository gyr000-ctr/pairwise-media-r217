
import time

import cases
import core


def main():
    for case in ("uniform", "skewed", "cancel", "many"):
        segs, n = cases.segments(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.accumulate(segs)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s segs=%d values=%d alloc=%d ms=%.3f sum=%.17g abs=%.17g"
              % (case, len(segs), n, st["alloc"], dt, got["sum"], got["abs_sum"]))
    segs, n = cases.ref_segments("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.accumulate(segs)
        dt = time.perf_counter() - t0
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk segments=%d values=%d values_per_s=%.0f" % (len(segs), n, best))
    print("done")


if __name__ == "__main__":
    main()
