# 约束核对表：q25_tagstream

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种版本及混排流在整块/逐字节/两字节/随机 1000 组切分下事件与汇总一致 | `core/core.py` `_inspect`（L58-86，版本宽 1/2/4 与几何判定）、`_frame_values`（L110-183，任意切分的跨片状态机：直接下标走片 + `stage` 只留当前帧前缀）、`parse`（L186-205） | `check.py` 一、L172-183：case=v1/v2/v3/mixed × whole/byte/pairs/random(k=2,5,23,1000)，每组同时与 `exact(raw)` 和 `witness.parse(parts)` 比对 `n/by_ver/tag_bytes/tag_digest/value_sum` | `cd q25_tagstream && <py312> check.py` → exit=0，末行 `OK tagstream`（连跑 3 次均 exit=0）。补充差分 fuzz（`/tmp/tagstream_probe/fuzz.py`，对 `exact` 与 `witness` 双参照）：`counts: {'ok': 13721, 'err': 0}`，13721 组切分/前缀/自定义流的计数、摘要、和全部一致 |
| C2 | 短流枚举全部两个切点（切点落在版本、填充、长度、取值、标签中间）结果一致 | 同 C1；切点任意落在字段中间时由 `_frame_values` 的 WAIT/补帧路径（L138-183）保证拼回同一逻辑帧 | `check.py` 三、L192-197：`cases.stream("tiny",19)`（n=44）枚举 `0≤i≤j≤n` 共 1035 个 `[raw[:i], raw[i:j], raw[j:]]` 三片段，逐个 `verify(..., exact(raw))` | `check.py` 全量通过 → `OK tagstream`（1035 个切点无 FAIL）。fuzz 另对 12 条随机短流枚举全部两切点（`fuzz.py` 第 3 段），无失败 |
| C3 | 与只读参照逐项相对误差 ≤1e-12，标签异或与字节总数精确相等 | `core/core.py` `_commit`（L89-107：`tag_bytes` 累加 L100、`acc[5] ^= zlib.crc32(...)` L104-106）；`parse` L199 用 `math.fsum(_frame_values(...))` 按提交顺序求和，与 `check.exact`（L113 `math.fsum(vals)`）同算法同序，结果逐位一致；`tag_digest` 返回前 `& 0xFFFFFFFF`（L204） | `check.py` `verify` L116-132（`REL=1e-12`，摘要/字节数精确相等 L123-125）；四、L199-204 病态数值 `numeric`（1e150/-1e150/5e149/1e16/±…/次正规）× whole/byte/random，分别比对 `exact` 与 `witness` | `bench.py` 原始行：`case=numeric bytes=156 frames=9 staging=0 ms=0.008 sum=4.9999999999999999e+149 by_ver=[3, 3, 3]`；`check.py` → `OK tagstream`。fuzz 中 core 与 `exact` 的 `value_sum` 全部 bit 相等（同 `math.fsum` 序列） |
| C4 | 尾部残帧按前缀丢弃不报错，已消费字节数与帧计数自报一致 | `_inspect` 对固定头未齐返回 `_WAIT_HEADER`（L74-76）、整帧未齐返回 `_WAIT_BODY`（L85-86）；`_frame_values` 流末不处理 `stage`（L110-183）即静默丢弃；`_STATS["bytes"] += clen`（L124）、`_STATS["frames"] = n`（L202） | `check.py` 六、L232-235：mixed/seed21 的 cut∈{0,1,2,5,11,13,17,len-1,len} 逐前缀比对 `exact(raw[:cut])`；七、L249-252 断言 `stats()["bytes"]==len(blob)` 且 `stats()["frames"]==got["n"]` | `check.py` → `OK tagstream`。补充测量（`/tmp/tagstream_probe/metrics.py`）原始行：`mem 4MB len=4194304 n=4052 ... stats.bytes=4194304`、`mem 1MB ... n=1013 ... stats.bytes=1048576`、`mem 4KB len=767 n=40 ... stats.bytes=767`，帧计数与返回 `n` 相同 |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | 暂存 `stage=bytearray()` 只持有当前未完成帧前缀，长度上界 `_MAX_FRAME=4+10+1024=1038`（L37、L117）；整片走下标零拷贝、仅拷贝末尾小尾巴（L140、L162），补帧只取所需字节（L174-178）；不保留取值列表（`math.fsum` 流式消费，L199） | `check.py` 七、L237-248：`peak_of` 用 `tracemalloc` 测单次调用新增峰值并断言 `peak > MEM_MAX(4096)` 失败；`core.stats()["staging"] > 4096` 失败；三档 blob 为 `v1/seed3[:4096]`、`bulk/seed4[:1<<20]`、`huge/seed5[:4<<20]` | `check.py` → `OK tagstream`（三档断言全部通过，否则打印 `FAIL ... 内存峰值 ...` 并 exit 1）。补充 tracemalloc 实测原始行：`mem 4KB ... tracemalloc_peak=1038 B stats.staging=0`；`mem 1MB ... tracemalloc_peak=2173 B stats.staging=121`；`mem 4MB ... tracemalloc_peak=2173 B stats.staging=484`（均 ≪ 4096；staging 为切在帧中间的前缀长度） |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每字节耗时涨幅 ≤10%；8 线程并发一致 | 热路径为帧级循环（每帧一次 `struct` 解包 + 一次 C 层 `zlib.crc32` + `math.fsum`），无逐字节 Python 状态循环；全部工作状态为 `parse` 调用内局部变量（`acc`/生成器/`stage`），并发互不共享解析状态 | `check.py` 八、L254-274：`best_pair` 交错 3 次取最小值，`ratio=tb/tn >= 20`；`per_unit_pair` reps=9 比较 raw8(82800B/80帧) 与 raw80(828000B/800帧) 每字节耗时，涨幅 ≤10%；九、L276-304：Barrier(8) 八线程各跑 2 组随机切分并双参照校验，结束后再 byte 复算 | 官方验收连跑 3 次均 `OK tagstream`（性能断言不过会打印 `FAIL 吞吐只有只读参照的 ... 倍` / `FAIL 规模放大 ...` 并 exit 1）。`bench.py` 原始行：`bulk bytes=1059840 frames=1024 bytes_per_s=1419139011`（best-of-3，≈1.42 GB/s ≫ 50 MB/s；另两次 check 内 bench 为 1496792793 / 1483738050 / 1494365617）。同机同方法补充测量：`raw8 ... witness=2.0023 ms core=0.0610 ms ratio=32.8x core MB/s=1358`；`per-byte small=0.67 ns big(10x)=0.67 ns growth=-0.22%`；`concurrency errors: [] OK` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `_inspect` 严格按参照 `witness._frame_len` 的判定时机与优先级抛码：版本非 1/2/3 → `ValueError(40001)`（L70-72，帧首字节即判）；填充非零 → `40004`（L78-80，头到齐后）；tl=0 或 >1024 → `40002`（L81-83）；取值 NaN/±Inf → `40003`（`_commit` L92-94）。异常即穿透 `parse` 终止当前流；解析状态全局部，新一次 `parse` 调用即恢复 | `check.py` 五、L206-230：10 个坏帧（覆盖四类码、含 v1/v2/v3 与 1025 长度、NaN/±Inf、两种填充畸形） each 以整块与逐字节两种喂法断言 `ValueError.args[0]==code`；L230 坏帧后对 good 流逐字节复算 | `check.py` → `OK tagstream`。差分 fuzz 400 个随机变异/截断/追加流，core 与 witness、`exact` 三方错误码完全一致（分布 `{40001:108, 40002:22, 40004:26, None:244}`，无一处码不一致）；9 组同帧多畸形优先级用例（含“坏填充但头未齐→静默丢弃”）core/witness 码一致；Python 3.14 下 7 组畸形 × 整块/逐字节亦全部返回正确码 |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。实现仅使用 `math`、`struct`、`zlib`（均标准库）。
- 验收命令：`cd q25_tagstream && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 运行环境与解释器说明（2026-12-10 实测）

- 只读参照 `witness.py` 内为 **Python 3.12 字节码**（marshal 载荷）。本机默认 `python` 指向 `/usr/bin/python3` = Python 3.14.4，加载该 witness 会段错误（exit 139）；Python 3.9/3.10/3.11 报 `bad marshal data (unknown type code)`；PyPy 3.12 同样无法加载。
- 可完整运行验收的解释器为 uv 安装的 CPython 3.12.16：
  `/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12`
  （同批 `q25_accumfp`/`q25_sketchbias`/`q25_mergewindow` 的 witness 同样只在 3.12 下可加载。）
- 本次所有验收原始输出均由该解释器执行，命令为：
  `cd /home/gyr/feedback/uid77099/q25_tagstream && <py312> check.py`（连续 3 次 exit=0，末行 `OK tagstream`），
  以及 `<py312> bench.py`（exit=0，输出见 C6 行）。
- 交付的 `core/core.py` 仅使用稳定标准库 API，已在 Python 3.12.16 与系统 Python 3.14.4 下分别通过功能/畸形/切分/并发自测；3.14 下仅 `witness` 字节码本身无法加载，与本组件无关。
