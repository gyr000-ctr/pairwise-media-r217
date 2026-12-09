
"""标签流的流式解析（现象：按网络分片切开后事件时多时少，切点落在字段中间还会丢事件）。

帧布局与错误码见 cases.py 的模块说明。错误码 40001 版本字节不支持、
40002 标签长度为零或超过 1024、40003 取值为 NaN 或无穷、40004 版本字段的
填充字节非零；同一帧命中多条时按 40001、40004、40002、40003 的顺序取第一条报出。
输入结束时不足一帧的尾部字节直接丢弃，不报错。
"""

_STATS = {"bytes": 0, "staging": 0, "frames": 0}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["staging"] = 0
    _STATS["frames"] = 0


def stats():
    """返回本模块计数器：已消费字节数、暂存区峰值字节数、已提交帧数。"""
    return dict(_STATS)


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"n", "by_ver", "tag_bytes", "tag_digest", "value_sum"}：帧数、
    三个版本各自的帧数、标签字节总数、各帧标签字节 crc32 的异或、取值之和。
    """
    raise NotImplementedError
