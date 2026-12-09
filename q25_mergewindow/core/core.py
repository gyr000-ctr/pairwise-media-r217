
"""重叠窗口合并（现象：窗口合并后的合计与逐点重算对不上，重叠越多差得越大）。

一个窗口是 (起点, 取值字节串)：每 8 字节为本机小端双精度取值，窗口长度 0..128，
窗口按起点不降序到达；同一位置的多条取值相加。
返回 {"covered", "total", "peak_overlap"}：被覆盖的位置数、逐位置合计之和、
单个位置上的最大窗口重叠条数。空输入返回 0、0.0、0。
错误码：40001 起点为负、40002 窗口长度超过 128 或字节数不是 8 的倍数、
40003 起点小于上一条窗口的起点（乱序到达）、40004 取值含 NaN 或无穷。
"""

_STATS = {"calls": 0, "alloc": 0}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、合并缓冲新增分配次数。"""
    return dict(_STATS)


def merge(windows):
    """windows: 窗口序列（按起点不降序，每项为 (起点, 取值字节串)）。

    返回 {"covered", "total", "peak_overlap"}；错误码见模块说明。
    """
    raise NotImplementedError
