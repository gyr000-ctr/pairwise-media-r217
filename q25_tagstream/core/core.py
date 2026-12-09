
"""标签流的流式解析（现象：按网络分片切开后事件时多时少，切点落在字段中间还会丢事件）。

帧布局与错误码见 cases.py 的模块说明。错误码 40001 版本字节不支持、
40002 标签长度为零或超过 1024、40003 取值为 NaN 或无穷、40004 版本字段的
填充字节非零；同一帧命中多条时按 40001、40004、40002、40003 的顺序取第一条报出。
输入结束时不足一帧的尾部字节直接丢弃，不报错。

实现要点
--------
* 解析在逻辑上是一个帧级状态机，与只读参照 witness._frame_len 的判定时机
  完全一致：版本字节在帧首立即判定；填充/标签长度要等版本字段后固定头
  （w + 2 长度 + 8 取值 = w + 10 字节）到齐才校验；整帧（w + 10 + tl）
  未到齐时静默等待/丢弃；取值 NaN/Inf 在整帧到齐后判定。
* 跨分片只保留“当前一帧”的残缺前缀到 ``stage``（最长 4+10+1024 = 1038
  字节）。整段分片内部直接按下标零拷贝走帧，只有末尾不足一帧的小尾巴
  拷入 stage；stage 已有前缀时，只从新分片补够完成当前帧所需的字节，
  剩余字节继续直接走帧，因此暂存峰值与分片大小无关。
* 汇总计数全部是单次调用的局部状态，可被多线程并发调用；模块级
  ``_STATS`` 仅用于资源/自检计数器。取值之和交给 ``math.fsum`` 增量
  消费帧生成器，与整块参照 ``exact`` 的 ``math.fsum`` 同序同算法，
  不保留取值列表，内存有界。
"""

import math
import struct
import zlib

_STATS = {"bytes": 0, "staging": 0, "frames": 0}

# 版本字节 -> 版本字段宽（含版本字节自身）。下标 0 与 4 以及 >=5 均为 0，
# 与只读参照 _WIDTH = (0, 1, 2, 4, 0) 的查表/回退一致。
_WIDTH = (0, 1, 2, 4, 0)
_MAXTAG = 1024
# 版本字段之后的固定部分：tag_len(u16 LE, 2) + 取值(f64 LE, 8)。
_FIXED_TAIL = 10
_MAX_FRAME = 4 + _FIXED_TAIL + _MAXTAG  # 1038，单帧最大长度
_INF = math.inf
_D = struct.Struct("<d")

# _inspect 的返回状态。
_WAIT_HEADER = 0  # 固定头（w+10）尚未到齐
_WAIT_BODY = 1    # 头已合法，但整帧（w+10+tl）尚未到齐
_OK = 2           # 整帧形状完整且头校验通过（取值合法性由提交处判定）


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["staging"] = 0
    _STATS["frames"] = 0


def stats():
    """返回本模块计数器：已消费字节数、暂存区峰值字节数、已提交帧数。"""
    return dict(_STATS)


def _inspect(buf, i, end):
    """检查 ``buf[i:end]`` 起始处的一帧几何与头部畸形。

    返回 ``(status, info)``：
      * ``(_OK, v, w, total)``：整帧字节已齐且版本/填充/长度合法；
      * ``(_WAIT_HEADER, need_len)`` / ``(_WAIT_BODY, need_len)``：
        还需 ``need_len`` 个“从帧首算起”的字节才能继续；
      * 畸形时直接抛 ``ValueError(错误码)``，错误码与优先级同参照。
    """
    v = buf[i]
    w = _WIDTH[v] if v < 5 else 0
    if w == 0:
        # 版本字节不属于 1/2/3：帧首第一个字节即可判定，立即终止。
        raise ValueError(40001)
    avail = end - i
    header_len = w + _FIXED_TAIL
    if avail < header_len:
        # 固定头未到齐：填充与长度字段尚不可判定，按残缺尾部处理。
        return _WAIT_HEADER, header_len
    for k in range(1, w):
        if buf[i + k]:
            raise ValueError(40004)
    tl = buf[i + w] | (buf[i + w + 1] << 8)
    if tl == 0 or tl > _MAXTAG:
        raise ValueError(40002)
    total = header_len + tl
    if avail < total:
        return _WAIT_BODY, total
    return _OK, v, w, total


def _commit(buf, start, w, total, acc):
    """整帧到齐后校验取值并累加全部汇总量，返回该帧取值。"""
    val = _D.unpack_from(buf, start + w + 2)[0]
    if val != val or val == _INF or val == -_INF:
        raise ValueError(40003)
    v = buf[start]
    tl = total - w - _FIXED_TAIL
    acc[0] += 1                       # n
    if v == 1:
        acc[1] += 1
    elif v == 2:
        acc[2] += 1
    else:
        acc[3] += 1
    acc[4] += tl                     # tag_bytes
    acc[5] ^= zlib.crc32(
        buf[start + w + _FIXED_TAIL:start + total]
    )                                # tag_digest 异或（crc32 已为无符号 32 位）
    return val


def _frame_values(chunks, acc):
    """流式状态机：逐片消费 ``chunks``，每提交一帧 yield 一个取值。

    ``acc`` 为可变计数列表 ``[n, c1, c2, c3, tag_bytes, digest]``；
    模块级 ``_STATS`` 的 bytes/staging 在此同步。所有跨片状态都是
    本生成器的局部变量，因而多个线程各自调用 ``parse`` 互不干扰。
    """
    stage = bytearray()   # 只保存当前未完成帧的前缀，长度始终 <= _MAX_FRAME
    peak = 0

    def note_stage_len(n):
        nonlocal peak
        if n > peak:
            peak = n
            if n > _STATS["staging"]:
                _STATS["staging"] = n

    for chunk in chunks:
        clen = len(chunk)
        _STATS["bytes"] += clen
        if clen == 0:
            continue

        if not stage:
            # 无跨片残留：直接在当前分片内按帧下标走，避免整段拷贝/缓存。
            i = 0
            while i < clen:
                r = _inspect(chunk, i, clen)
                if r[0] != _OK:
                    # 末尾不足一帧的小尾巴（< need <= 1038）拷入暂存。
                    stage.extend(chunk[i:clen])
                    note_stage_len(len(stage))
                    break
                _status, _v, w, total = r
                yield _commit(chunk, i, w, total, acc)
                i += total
            continue

        # 上一片留下了当前帧前缀：先从本片补够该帧，再直接走本片剩余部分。
        pos = 0
        while True:
            m = len(stage)
            r = _inspect(stage, 0, m)
            if r[0] == _OK:
                _status, _v, w, total = r
                yield _commit(stage, 0, w, total, acc)
                stage.clear()
                if pos < clen:
                    i = pos
                    while i < clen:
                        r2 = _inspect(chunk, i, clen)
                        if r2[0] != _OK:
                            stage.extend(chunk[i:clen])
                            note_stage_len(len(stage))
                            break
                        _s2, _v2, w2, total2 = r2
                        yield _commit(chunk, i, w2, total2, acc)
                        i += total2
                break

            need = r[1]              # 从帧首算起需要的总字节数
            take = need - m
            avail = clen - pos
            if take > avail:
                take = avail
            if take <= 0:
                # 本片已耗尽，残留前缀留待下一片；流结束时由调用方静默丢弃。
                break
            stage.extend(chunk[pos:pos + take])
            pos += take
            note_stage_len(len(stage))

    if peak > _STATS["staging"]:
        _STATS["staging"] = peak


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"n", "by_ver", "tag_bytes", "tag_digest", "value_sum"}：帧数、
    三个版本各自的帧数、标签字节总数、各帧标签字节 crc32 的异或、取值之和。

    遇到四类畸形之一时抛 ``ValueError(40001|40002|40003|40004)`` 并终止
    当前流；输入结束时不足一帧的尾部静默丢弃。本函数无跨调用可变解析
    状态，可被多线程并发调用。
    """
    acc = [0, 0, 0, 0, 0, 0]
    # 与整块参照相同的 math.fsum 算法、相同的取值顺序 -> 结果逐位一致，
    # 且 fsum 内部部分和数组有界，不保留整支流的取值。
    value_sum = math.fsum(_frame_values(chunks, acc))
    n, c1, c2, c3, tag_bytes, digest = acc
    _STATS["frames"] = n
    return {
        "n": n,
        "by_ver": [c1, c2, c3],
        "tag_bytes": tag_bytes,
        "tag_digest": digest & 0xFFFFFFFF,
        "value_sum": value_sum,
    }
