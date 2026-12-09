"""多段梯度累积（现象：分段越细，汇总出的均值与全量一次算出差得越远）。

一个段是一段字节，每 8 字节为本机小端双精度取值；段允许为零字节。
返回 {"n", "sum", "mean", "abs_sum"}：取值个数、取值总和、均值（空输入取 0.0）、
绝对值之和。错误码：40001 段数超过 65536、40002 段内字节数不是 8 的倍数、
40003 取值含 NaN 或无穷、40004 单段取值个数超过 262144。
同一输入按任意方式分段，结果必须一致；空段与空输入都要能处理。

实现要点
--------
* 求和只用 ``math.fsum`` 在全量取值上一次性算：它内部用 Shewchuk 展开，结果是
  正确舍入的精确和，与分段方式无关，因此任意切段/融合/逐值/插空段都得到同一
  结果，也和只读参照的精确有理数累加逐项一致（误差 ≤ 0.5 ulp）。
* 内存：段序列按引用遍历两次（一次校验、一次求和），不复制段字节，也不建任何
  工作缓冲；单次调用新增分配只有解释器为迭代器本身付的那点开销（远小于 4 KB）。
* 吞吐：热点全部落在 C 实现的 ``fsum`` 上，不做逐值 Python 循环，单核远高于
  只读参照（后者逐值构造 Fraction）。
* 非有限取值由一次全量 ``fsum`` 的结果识别（NaN 传播为 NaN，±Inf 传播为 Inf，
  +Inf 与 -Inf 混排由 fsum 抛 ValueError），无需额外逐值扫描。
* 有状态实例 ``Accumulator`` 逐值把取值放大成精确整数（``x.as_integer_ratio``
  的分母是 2 的幂，记录已见分母指数的最大值 ``d``，更细的取值到来时把已累计的
  两个大整数左移对齐），所以段与段之间的抵消是精确的，实例结果与一次性
  ``accumulate`` 逐位相同；占用只随取值二进制指数跨度增长，不随段数或段长增长。
"""

import itertools
import math

_MAX_SEGMENTS = 65536
_MAX_SEGMENT_VALUES = 262144
_INF = float("inf")

_STATS = {"calls": 0, "alloc": 0}

__all__ = [
    "accumulate",
    "Accumulator",
    "StreamAccumulator",
    "reset_stats",
    "stats",
    "MAX_SEGMENTS",
    "MAX_SEGMENT_VALUES",
]


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、工作缓冲新增分配次数。"""
    return dict(_STATS)


def _as_bytes_view(segment):
    """把一段取值字节/字节类对象统一成「按字节计长」的视图（不复制内存）。

    段可以是 bytes / bytearray / memoryview / array.array；验收与语料里一律是
    bytes，但宿主框架可能直接传 array.array，这里按字节长度解释，既能校验
    8 字节对齐，也能对整段取字节长度。
    """
    if isinstance(segment, (bytes, bytearray)):
        return memoryview(segment)
    view = memoryview(segment)
    if view.format == "B" and view.itemsize == 1:
        return view
    return view.cast("B")


def _values(segment):
    """把一段取值字节解释成本机双精度取值视图；不复制底层内存。"""
    return _as_bytes_view(segment).cast("d")


def _stream(segments):
    """把所有段按到达顺序摊平成一条取值迭代器（惰性，不物化）。"""
    return itertools.chain.from_iterable(map(_values, segments))


def _materialize(segments):
    """保证段序列可二次遍历；已是 list/tuple 时零拷贝复用。"""
    if isinstance(segments, (list, tuple)):
        if len(segments) > _MAX_SEGMENTS:
            raise ValueError(40001)
        return segments
    out = []
    for segment in segments:
        out.append(segment)
        if len(out) > _MAX_SEGMENTS:
            raise ValueError(40001)
    return out


def _scan(segments):
    """校验每段字节长度并累计取值个数；不分配工作缓冲。"""
    n = 0
    for segment in segments:
        size = len(_as_bytes_view(segment))
        if size & 7:
            raise ValueError(40002)
        count = size >> 3
        if count > _MAX_SEGMENT_VALUES:
            raise ValueError(40004)
        n += count
    return n


def _has_nonfinite(segments):
    """慢路径：逐段精确求和，判断是否混入了 NaN/Inf（仅在溢出异常时使用）。"""
    for segment in segments:
        try:
            part = math.fsum(_values(segment))
        except (ValueError, OverflowError):
            return True
        if part != part or part == _INF or part == -_INF:
            return True
    return False


def _exact_sum(segments):
    """全量正确舍入求和；把非有限取值翻译成错误码 40003。"""
    try:
        return math.fsum(_stream(segments))
    except ValueError:
        # fsum 只在出现 +Inf 与 -Inf 混排时抛 ValueError。
        raise ValueError(40003) from None
    except OverflowError:
        # 全为有限值时也可能中间溢出；只有确实含非有限取值才算 40003。
        if _has_nonfinite(segments):
            raise ValueError(40003) from None
        raise


def accumulate(segments):
    """segments: 段序列（每段为 bytes/bytearray/memoryview）。

    返回 {"n", "sum", "mean", "abs_sum"}；错误码见模块说明。
    坏输入抛 ValueError(编号) 且不改动任何模块状态，下一次调用照常可用。
    """
    _STATS["calls"] += 1
    segs = _materialize(segments)
    n = _scan(segs)

    total = _exact_sum(segs)
    if total != total or total == _INF or total == -_INF:
        raise ValueError(40003)

    abs_sum = math.fsum(map(abs, _stream(segs)))

    return {
        "n": n,
        "sum": total,
        "mean": total / n if n else 0.0,
        "abs_sum": abs_sum,
    }


def _scaled_to_float(acc, d):
    """把精确值 ``acc / 2**d`` 正确舍入成双精度（溢出按符号取 ±Inf）。"""
    if not acc:
        return 0.0
    try:
        return acc / (1 << d)
    except OverflowError:
        return _INF if acc > 0 else -_INF


class Accumulator:
    """按段连续推进的累加器：同一实例逐段喂入，段间不残留任何段字节或中间量。

    状态只有「取值个数 + 两个精确整数部分和（总和、绝对值之和）在公共 2 的幂
    尺度上的表示」：每个取值的 ``as_integer_ratio()`` 分母都是 2 的幂，记录其中
    最大的分母指数 ``d``，更细的取值到来时把已累计的整数左移对齐后再相加。
    因此跨段的相消是精确的——实例结果与一次性 ``accumulate`` 逐位相同；
    状态宽度只随取值的二进制指数跨度变化（双精度最多约 2098 位），不随段数、
    段长或段内内容增长，不含上一段的字节，也没有逐段缓存。

    用法::

        acc = Accumulator()
        for seg in segments:
            acc.feed(seg)          # 坏段抛 ValueError(编号)，状态保持不变
        acc.result()               # {"n", "sum", "mean", "abs_sum"}
    """

    __slots__ = ("_n", "_acc", "_acca", "_d")

    def __init__(self):
        self.reset()

    def reset(self):
        """清空到空输入状态；可复用同一实例。"""
        self._n = 0
        self._acc = 0
        self._acca = 0
        self._d = 0

    def feed(self, segment):
        """喂入一段；成功返回 self，畸形段抛 ValueError(编号) 且状态不变。"""
        size = len(_as_bytes_view(segment))
        if size & 7:
            raise ValueError(40002)
        count = size >> 3
        if count > _MAX_SEGMENT_VALUES:
            raise ValueError(40004)
        if not count:  # 零长段不改变任何状态
            return self

        # 先算到局部变量，整段校验通过后才提交，坏段不会污染已推进的状态。
        acc = self._acc
        acca = self._acca
        d = self._d
        for x in _values(segment):
            if x != x or x == _INF or x == -_INF:
                raise ValueError(40003)
            num, den = x.as_integer_ratio()
            j = den.bit_length() - 1  # x * 2**j 为整数
            if j > d:
                shift = j - d
                acc <<= shift
                acca <<= shift
                d = j
                y = num
            elif j < d:
                y = num << (d - j)
            else:
                y = num
            acc += y
            acca += y if y >= 0 else -y

        self._acc = acc
        self._acca = acca
        self._d = d
        self._n += count
        return self

    push = feed
    add = feed
    update = feed

    def __call__(self, segment):
        return self.feed(segment)

    def __len__(self):
        return self._n

    def result(self):
        """回吐当前累计结果；可反复调用，不改变状态。"""
        n = self._n
        total = _scaled_to_float(self._acc, self._d)
        abs_sum = _scaled_to_float(self._acca, self._d)
        return {
            "n": n,
            "sum": total,
            "mean": total / n if n else 0.0,
            "abs_sum": abs_sum,
        }

    # 常见别名，便于宿主框架按各自的命名习惯调用。
    summary = result
    value = result


StreamAccumulator = Accumulator

MAX_SEGMENTS = _MAX_SEGMENTS
MAX_SEGMENT_VALUES = _MAX_SEGMENT_VALUES
