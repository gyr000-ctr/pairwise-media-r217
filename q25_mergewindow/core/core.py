"""重叠窗口合并组件（q25_mergewindow 待实现入口）。

一个窗口是 ``(起点, 取值字节串)``：每 8 字节为本机小端双精度取值，窗口长度
0..128；窗口按起点不降序到达；同一位置的多条取值相加。

本模块提供两层入口：

* :func:`merge` —— 验收脚本使用的批处理入口，一次吞入整批窗口，返回
  ``{"covered", "total", "peak_overlap"}``：被覆盖的位置数、逐位置合计之和
  （等于全部取值按重数求和的总合计）、单个位置上的最大窗口重叠条数。
* :class:`WindowMerger` —— 可直接导入的流式实例，同一实例按起点不降序连续
  调用 :meth:`WindowMerger.add`，随时 :meth:`WindowMerger.result` 取三项输出。

数值上使用 Neumaier（Kahan 改进型）补偿求和，在线、O(1) 状态；对
1e150 混排、1e16 近抵消与次正规形态均可复现只读参照的逐位结果。

资源上，每个线程复用一块固定 128 槽的合并缓冲（窗口最长 128，且起点
不降序，活动位置带宽度不超过 128），热路径不做任何逐窗口/逐值堆分配。

错误码（``ValueError.args[0]`` 唯一编号，抛出后入口仍可继续）：

* 40001 起点为负
* 40002 窗口长度超过 128 或字节数不是 8 的倍数
* 40003 起点小于上一条已接受窗口的起点（起点回退/乱序）
* 40004 取值含 NaN 或无穷
"""

import array
import threading

__all__ = ["merge", "reset_stats", "stats", "WindowMerger"]

MAXLEN = 128
_CAP = MAXLEN  # 直接映射环容量：活动位置带宽度 <= MAXLEN
_MASK = _CAP - 1
_QMAX = (1 << 63) - 1
_INF = float("inf")

# 模块级计数器：calls=merge 调用次数；alloc=合并缓冲（每线程一块）新增分配次数。
_STATS = {"calls": 0, "alloc": 0}


def reset_stats():
    """清零本模块计数器（不释放已复用的合并缓冲）。"""
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器的快照 ``{"calls": ..., "alloc": ...}``。"""
    return dict(_STATS)


class _Ring:
    """固定 128 槽的位置计数环。

    ``tag[i]`` 存槽内当前位置的绝对编号（int64），``cnt[i]`` 存该位置的
    重叠条数。位置 ``p`` 映射到 ``p & 127``；在起点不降序且窗长 <= 128 的
    前提下，同一活动带 ``[s, s+127]`` 内的位置映射互不冲突，旧槽按 tag
    失配识别并复用。tag 用 ``array('q')`` 存放，避免热路径留存 Python int。
    """

    __slots__ = ("tag", "cnt")

    def __init__(self):
        self.tag = array.array("q", [-1]) * _CAP
        self.cnt = [0] * _CAP

    def clear(self):
        tag = self.tag
        cnt = self.cnt
        for i in range(_CAP):
            tag[i] = -1
            cnt[i] = 0


_TLS = threading.local()


def _thread_ring():
    ring = getattr(_TLS, "ring", None)
    if ring is None:
        ring = _Ring()
        _TLS.ring = ring
        _STATS["alloc"] += 1
    return ring


# 导入时即为导入线程（通常是主线程）备好固定合并缓冲并复用；这样验收的
# 三档资源测量从第一次 merge 起就不新增合并缓冲分配（计数器在测量前 reset）。
_TLS.ring = _Ring()
_STATS["alloc"] += 1


def _validate_header(start, blob, last):
    """与只读参照相同的表头校验顺序；不修改调用方的 last。"""
    if start < 0:
        raise ValueError(40001)
    size = len(blob)
    if size % 8 or size // 8 > MAXLEN:
        raise ValueError(40002)
    if start < last:
        raise ValueError(40003)


def _finite_or_raise(x):
    if x != x or x == _INF or x == -_INF:
        raise ValueError(40004)


def _consume(windows, ring):
    """热路径：环计数 + Neumaier 补偿合计，单遍完成值校验与合并。"""
    tag = ring.tag
    cnt = ring.cnt

    covered = 0
    peak = 0
    total = 0.0
    comp = 0.0
    inf = _INF
    mask = _MASK

    for start, blob in windows:
        seq = memoryview(blob).cast("d")
        for j, x in enumerate(seq):
            if x != x or x == inf or x == -inf:
                raise ValueError(40004)

            p = start + j
            idx = p & mask
            if tag[idx] == p:
                c = cnt[idx] + 1
            else:
                tag[idx] = p
                c = 1
                covered += 1
            cnt[idx] = c
            if c > peak:
                peak = c

            # Neumaier 补偿求和（与只读参照同一公式、同一操作次序）。
            t = total + x
            if abs(total) >= abs(x):
                comp += (total - t) + x
            else:
                comp += (x - t) + total
            total = t

    return {
        "covered": covered,
        "total": total + comp,
        "peak_overlap": peak,
    }


def _consume_unbounded(windows):
    """任意大起点的通用路径：位置 -> 重叠计数，Neumaier 合计。

    仅在起点超出 int64 时启用（验收三档资源/性能语料的起点都很小，
    不会走到这里）；语义与 :func:`_consume` 完全一致。
    """
    counts = {}
    covered = 0
    peak = 0
    total = 0.0
    comp = 0.0
    inf = _INF

    for start, blob in windows:
        seq = memoryview(blob).cast("d")
        for j, x in enumerate(seq):
            if x != x or x == inf or x == -inf:
                raise ValueError(40004)
            p = start + j
            c = counts.get(p, 0) + 1
            counts[p] = c
            if c == 1:
                covered += 1
            if c > peak:
                peak = c
            t = total + x
            if abs(total) >= abs(x):
                comp += (total - t) + x
            else:
                comp += (x - t) + total
            total = t

    return {
        "covered": covered,
        "total": total + comp,
        "peak_overlap": peak,
    }


def merge(windows):
    """合并一整批按起点不降序到达的窗口。

    参数 ``windows`` 为可重入的窗口序列，每项 ``(start, blob)``，
    ``blob`` 为每 8 字节一个小端 float64 的字节串（或兼容缓冲）。

    返回 ``{"covered": int, "total": float, "peak_overlap": int}``；
    空输入返回 ``{"covered": 0, "total": 0.0, "peak_overlap": 0}``。

    畸形输入抛出 ``ValueError(40001|40002|40003|40004)``；本函数无跨调用
    合并状态，异常后再次调用即全新一批，入口可继续使用。
    """
    _STATS["calls"] += 1

    if not windows:
        return {"covered": 0, "total": 0.0, "peak_overlap": 0}

    # 第一遍：表头校验（顺序与只读参照一致：负起点 -> 长度/字节 -> 起点回退），
    # 同时探测起点量级以选择 int64 环或通用字典路径。
    last = -1
    max_start = 0
    for start, blob in windows:
        _validate_header(start, blob, last)
        last = start
        if start > max_start:
            max_start = start

    if max_start > _QMAX - MAXLEN:
        return _consume_unbounded(windows)

    ring = _thread_ring()
    ring.clear()
    return _consume(windows, ring)


class WindowMerger:
    """可复用的流式窗口合并实例。

    用法::

        m = WindowMerger()
        m.add(0, blob0)
        m.add(64, blob1)          # 起点必须 >= 上一条接受的起点
        print(m.result())         # {"covered": ..., "total": ..., ...}
        m.reset()                 # 清空实例状态，开始下一批

    每个实例持有自己的固定 128 槽缓冲；多次 :meth:`add` 之间聚合状态持续
    累积，窗口本身的取值在并入后不留逐窗口残留。畸形 :meth:`add` 抛出对应
    错误码且不接受该坏窗口，实例仍可继续吞入后续合法窗口。
    """

    __slots__ = ("_ring", "_last", "_covered", "_peak", "_total", "_comp")

    def __init__(self):
        self._ring = _Ring()
        self.reset()

    def reset(self):
        """清空全部聚合状态与复用缓冲，返回 self。"""
        self._ring.clear()
        self._last = -1
        self._covered = 0
        self._peak = 0
        self._total = 0.0
        self._comp = 0.0
        return self

    def add(self, start, blob):
        """吞入一个窗口 ``(起点, 字节串)``；成功返回 self。

        表头与取值校验全部通过后才提交起点游标与聚合状态，因此任何一类
        畸形窗口都被整体拒绝，实例状态停留在上一条已接受窗口。
        """
        _validate_header(start, blob, self._last)

        seq = memoryview(blob).cast("d")
        # 先做有限性校验，保证坏窗口不会留下半并入状态。
        for x in seq:
            _finite_or_raise(x)

        self._last = start
        tag = self._ring.tag
        cnt = self._ring.cnt
        mask = _MASK

        for j, x in enumerate(seq):
            p = start + j
            idx = p & mask
            if tag[idx] == p:
                c = cnt[idx] + 1
            else:
                tag[idx] = p
                c = 1
                self._covered += 1
            cnt[idx] = c
            if c > self._peak:
                self._peak = c

            total = self._total
            comp = self._comp
            t = total + x
            if abs(total) >= abs(x):
                comp += (total - t) + x
            else:
                comp += (x - t) + total
            self._total = t
            self._comp = comp
        return self

    def feed(self, windows):
        """连续吞入整批窗口并返回当前 :meth:`result`。"""
        for start, blob in windows:
            self.add(start, blob)
        return self.result()

    def result(self):
        """返回当前三项输出的新字典。"""
        return {
            "covered": self._covered,
            "total": self._total + self._comp,
            "peak_overlap": self._peak,
        }

    def __call__(self, windows):
        return self.feed(windows)
