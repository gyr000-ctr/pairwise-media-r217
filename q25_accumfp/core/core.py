
"""多段梯度累积（现象：分段越细，汇总出的均值与全量一次算出差得越远）。

一个段是一段字节，每 8 字节为本机小端双精度取值；段允许为零字节。
返回 {"n", "sum", "mean", "abs_sum"}：取值个数、取值总和、均值（空输入取 0.0）、
绝对值之和。错误码：40001 段数超过 65536、40002 段内字节数不是 8 的倍数、
40003 取值含 NaN 或无穷、40004 单段取值个数超过 262144。
同一输入按任意方式分段，结果必须一致；空段与空输入都要能处理。
"""

_STATS = {"calls": 0, "alloc": 0}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、工作缓冲新增分配次数。"""
    return dict(_STATS)


def accumulate(segments):
    """segments: 段序列（每段为 bytes/bytearray/memoryview）。

    返回 {"n", "sum", "mean", "abs_sum"}；错误码见模块说明。
    """
    raise NotImplementedError
