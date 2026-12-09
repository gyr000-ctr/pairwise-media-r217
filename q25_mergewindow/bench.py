
import time

import cases
import core


def main():
    for case in ("uniform", "overlap", "same", "gap", "cancel"):
        wins, n = cases.windows(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.merge(wins)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s windows=%d values=%d alloc=%d ms=%.3f covered=%d total=%.17g peak=%d"
              % (case, len(wins), n, st["alloc"], dt, got["covered"], got["total"],
                 got["peak_overlap"]))
    wins, n = cases.windows("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.merge(wins)
        dt = time.perf_counter() - t0
        rate = n / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk windows=%d values=%d values_per_s=%.0f" % (len(wins), n, best))
    print("done")


if __name__ == "__main__":
    main()
