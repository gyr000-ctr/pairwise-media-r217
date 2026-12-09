"""有偏采样纠正与统计不变量（现象：概率纠正后统计量仍随顺序漂移，同键重复被重复计入）。

每条上报是 (键, 取值, 包含概率)；键取值 0..383，同一个键重复上报时只按首次计入。
结果给出不同键数、按包含概率倒数加权的总权重、该权重下的加权均值（自归一化）、
以及权重最大的键（同权重取小键）。空输入给出 0、0.0、0.0、-1。
错误码：40004 键越界、40002 概率为 NaN、40001 概率非正或超过 1、
40003 取值为 NaN 或无穷（同一上报命中多条时按此顺序取第一条）。

实现要点
--------
* 键域是固定的 0..383，统计表就是一张 384 槽的直索引表，模块导入时一次性分配、
  跨调用复用；热路径 O(1) 查重，不做线性扫描、不保存逐条上报。
* 双精度槽放在 ``array('d')`` 的预分配缓冲里：槽位写入只复制 C double，
  不会让本次调用产生的 Python float 对象长期挂在统计表上（资源验收按
  tracemalloc 新增峰值 ≤4 KiB 计量）。
* 每次调用用单调纪元标记本调用占用的槽，无需清空整表；坏输入中断后下一次调用
  自然使用新纪元，入口始终可继续。
* 所有调用经同一把锁串行化统计表访问，八线程并发得到一致结果；锁只在调用粒度。
* 汇总一律按键升序、对每键的确定贡献做 ``math.fsum``（单次正确舍入的精确求和），
  因此同一批数据无论重复几轮、如何交织、是否整体逆序（重复上报载荷相同），
  四个结果逐位相同，且与精确有理参照的偏差远小于 1e-12。
"""

import math
import threading
from array import array

_KEYS = 384
_INF = math.inf
_NINF = -math.inf

# 模块级计数器（契约固定名称）：calls=入口调用次数；alloc=统计表新增分配次数。
# 统计表在导入时一次性建好并永久复用，处理过程中绝不新增/扩容，故 alloc 恒为 0。
_STATS = {"calls": 0, "alloc": 0}

# 384 槽直索引统计表（跨调用复用）。
# _gen[k]：槽 k 当前归属的调用纪元；0 表示从未使用。
_gen = [0] * _KEYS
# _w[k]：该键首次上报的包含概率倒数 w = 1/p（C double 槽）。
_w = array("d", [0.0]) * _KEYS
# _t[k]：该键的加权取值 t = val / p（C double 槽）。
_t = array("d", [0.0]) * _KEYS

_epoch = 0
_lock = threading.Lock()


def reset_stats():
    """重置本模块计数器（不销毁、不重建复用统计表）。"""
    _STATS["calls"] = 0
    _STATS["alloc"] = 0


def stats():
    """返回本模块计数器：调用次数、统计表新增分配次数。"""
    return dict(_STATS)


def summarize(items):
    """消费上报流 ``items``（只能顺序取一次）并返回四项统计。

    返回 ``{"n", "w_total", "ht_mean", "top_key"}``。
    遇到第一条畸形上报时抛出 ``ValueError(错误码)`` 并终止本次调用；
    统计表按调用纪元隔离，之后再次调用入口仍可正常使用。
    """
    global _epoch

    with _lock:
        _STATS["calls"] += 1
        _epoch += 1
        ep = _epoch

        gen = _gen
        warr = _w
        tarr = _t
        keys = _KEYS
        inf = _INF
        ninf = _NINF

        n = 0
        for item in items:
            key, val, p = item

            # 校验顺序与只读参照严格一致：键越界 -> 概率 NaN ->
            # 概率非正/大于 1 -> 取值 NaN/无穷（同一条命中多条取最前者）。
            if type(key) is not int:
                # 契约键为 0..383 的整数；布尔/整数子类走 __index__，
                # 其余类型（浮点、字符串等）一律按键越界处理。
                try:
                    key = key.__index__()
                except AttributeError:
                    raise ValueError(40004)
            if key < 0 or key >= keys:
                raise ValueError(40004)

            if p != p:  # NaN
                raise ValueError(40002)
            if p <= 0.0 or p > 1.0:
                raise ValueError(40001)

            if val != val or val == inf or val == ninf:
                raise ValueError(40003)

            if gen[key] == ep:
                # 同键重复上报：只按首次计入，重复记录（即使畸形校验已通过）跳过。
                continue

            # 该键首次计入：概率倒数权重与加权取值。
            w = 1.0 / p
            gen[key] = ep
            warr[key] = w
            tarr[key] = val / p
            n += 1

        if n == 0:
            return {"n": 0, "w_total": 0.0, "ht_mean": 0.0, "top_key": -1}

        # 按键升序做确定性的精确求和：顺序无关、逐位稳定。
        w_total = math.fsum(warr[k] for k in range(keys) if gen[k] == ep)
        x_total = math.fsum(tarr[k] for k in range(keys) if gen[k] == ep)

        # 权重最大的键；严格大于 + 升序扫描 => 同权重取小键，且与注入顺序无关。
        top_key = -1
        best_w = -1.0
        for k in range(keys):
            if gen[k] == ep:
                w = warr[k]
                if w > best_w:
                    best_w = w
                    top_key = k

        return {
            "n": n,
            "w_total": w_total,
            "ht_mean": x_total / w_total,
            "top_key": top_key,
        }
