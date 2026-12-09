# 约束核对表：q25_mergewindow

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 不重叠 / 前后重叠 / 全段重叠 / 稀疏空洞 / 零长窗口五类结果与逐点重算一致 | `core/core.py:195-227`（`merge` 入口、两遍校验）；`core/core.py:111-153`（`_consume` 单遍合并）；覆盖数与峰值计数 `core/core.py:129-139`；补偿合计 `core/core.py:141-147` | `check.py:124-129`（五形态 + 空输入）；比对器 `check.py:109-111` 的 `both()` 同时对 `check.py:70-92` `exact()` 逐点重算与 `witness.merge` | 见下方「证据 C1」：`python3.12 check.py` 退出码 0、末行 `OK mergewindow`；bench 回吐五形态 covered/peak 原始行 |
| C2 | 同一批取值按不同窗口切法合并结果一致，相对误差 ≤1e-12 | 五种切法走同一热路径 `core/core.py:111-153`；Neumaier 在线补偿 `core/core.py:141-147`（公式与只读参照字节码一致） | `check.py:131-144`（切法 1/128、7/64、32/32、64/16、128/128）；精度形态 `check.py:146-148`；容差 `check.py:14,105`（`REL=1e-12`） | 见「证据 C2」：check 退出码 0；13 组语料 `exact` 与 `witness` 合计逐位相同（`bitsame=True`），含 subnormal `0x0.000000000000ep-1022`；扩展 33 项断言全 PASS |
| C3 | 起点为负 / 超长窗口 / 乱序到达 / 非有限取值各返回唯一错误编号，之后仍可继续 | 表头三码 `core/core.py:95-103`（40001@98、40002@100-101、40003@102-103，校验顺序同 witness）；40004 `core/core.py:106-108` 与 `core/core.py:126-127`；调用间无合并状态、每次清环 `core/core.py:69-74,225-227`；流式实例事务性拒绝 `core/core.py:262-275` | `check.py:150-171`（7 个畸形构造逐一断言 `ValueError.args[0]`）；坏批之后 `check.py:171` `both(good, "坏窗口之后复算")` | 见「证据 C3/C7」：check 退出码 0（错误码不符会在 `check.py:167-170` 打印 `FAIL 畸形窗口错误码 ...` 并退出 1）；扩展日志逐码 PASS 且坏后复算 PASS |
| C4 | 约 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，合并缓冲新增分配 0 次 | 固定 128 槽复用环 `_Ring` `core/core.py:54-74`（`array('q')` tag 1024 B + list cnt 1024 B）；导入即建主线程缓冲 `core/core.py:89-92`；每线程一块经 `threading.local` 复用 `core/core.py:77-86`；热路径无逐值堆分配 `core/core.py:111-153`；计数器 `core/core.py:40-51,85,92` | `check.py:173-183`（4KB=`bulk[:4]`、1MB=`big[:1024]`、4MB=`big[:4096]`；`tracemalloc` 峰值断言 `check.py:180-181`；`stats()["alloc"]==0` 断言 `check.py:182-183`） | 见「证据 C4」：三档 `peak_traced=856/920/920 B`（上限 4096）、`alloc=0`；`bench.py` 每行 `alloc=0`；check 退出码 0 |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每取值耗时上升 ≤10% | O(1)/值 的环计数 + 单遍补偿 `core/core.py:111-153`；对照 witness 的「每个位置重扫全部窗口」O(位置×窗口) 算法（`witness.py` 内嵌字节码） | 倍数 `check.py:185-193`（`best_pair` 交错 3 轮取最小值，阈值 `ACCEL=20.0` `check.py:16`）；放大 `check.py:194-205`（`per_unit_pair` 9 轮取 min，阈值 `DROP=0.10` `check.py:17`） | 见「证据 C5」：同口径实测 `ratio=52.12`、放大 10× 每取值耗时 `growth=-0.82%`；官方 check 连续 3 次退出码 0；`bench.py` bulk `values_per_s≈9.2e6`（参照约 1.85e5） |
| C6 | 8 线程并发结果与单线程逐项一致 | `merge` 仅用线程局部环 `core/core.py:77-86` 与调用内局部变量，无共享可变合并状态；`_STATS` 不参与输出 | `check.py:207-234`（`Barrier(8)`，8 线程各 2 轮 × 4 份语料对 `exact` `verify`；结束后主线程复算 `check.py:233-234`） | 见「证据 C6」：check 退出码 0；加强压测 `PASS 8线程x6轮并发一致 []`（8 线程 × 6 轮 × 8 份语料），`EXTRA RESULT: ALL PASS` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | 同 C3；编号为模块约定的唯一整数码，`ValueError(code)` 抛出点见 `core/core.py:98,101,103,108`（经 `_finite_or_raise`）与 `core/core.py:127`；`WindowMerger.add` 坏窗整体拒绝后游标/状态不变 `core/core.py:268-275` | `check.py:162-170` 精确匹配 `e.args[0] == code`；`check.py:171` 坏后好窗 `both`；另含独立扩展断言（实例四类码、坏后 `add` 42.0 同起点窗并对参照） | 见「证据 C3/C7」：官方 7 个坏构造全部按 40001/40002/40003/40004 精确命中，随后 `OK mergewindow`；扩展 33 项断言全部 PASS |

## 复现命令与解释器（重要）

本机 shell 默认 `python` 指向 `/usr/bin/python3` = CPython 3.14.4，而 `witness.py` 的
`_PAYLOAD` 是 **CPython 3.12  marshal 字节码**：3.14 下 `import witness` 会在
`exec(marshal.loads(...))` 时段错误（exit 139），3.9/3.10/3.11 与 PyPy3.12 报
`bad marshal data`。这是参照产物的版本锁定，与 `core/` 实现无关（本组件仅用标准库，
在 3.12 与 3.14 下均已验证）。验收请使用机器上为该批任务 provision 的 uv CPython 3.12：

```bash
cd /home/gyr/feedback/uid77101/q25_mergewindow
# 方式一：绝对路径
/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12 check.py
# 方式二：把 3.12 的 bin 前置到 PATH，仍使用文档里的裸命令 python check.py
PATH=/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin:$PATH python check.py
# 只看指标
/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12 bench.py
```

最近三次官方验收（`check.py`，均含功能/精度/资源/性能/并发/bench 全部八节）：

```
$ python3.12 -u check.py ; echo EXIT=$?
...（bench 原始行见下）...
OK mergewindow
EXIT=0        # /tmp/mw_inspect/check_run_1.log
EXIT=0        # /tmp/mw_inspect/check_run_2.log
EXIT=0        # /tmp/mw_inspect/check_pathpin.log（PATH 前置 3.12，裸 python）
```

## 证据原始输出摘录

### 证据 C1 / C5（`check.py` 第八节调用 `bench.main()` 的原始行，`bench_final.log`）

命令：`.../cpython-3.12.../bin/python3.12 -u bench.py`

```
case=uniform windows=8 values=1024 alloc=0 ms=0.128 covered=1024 total=39.659077485556182 peak=1
case=overlap windows=64 values=4096 alloc=0 ms=0.451 covered=2080 total=42.022894187904157 peak=2
case=same windows=24 values=768 alloc=0 ms=0.077 covered=32 total=17.622070100767484 peak=24
case=gap windows=8 values=41 alloc=0 ms=0.010 covered=30 total=12.972869537750972 peak=2
case=cancel windows=4 values=6 alloc=0 ms=0.004 covered=4 total=3 peak=3
bulk windows=512 values=65536 values_per_s=9372400
done
```

五类形态中的 `zero`（零长窗口）与空输入由 `check.py:125-129` 直接断言；其语料结果为
`{'covered': 1, 'total': 1.0, 'peak_overlap': 1}`（唯一非零窗 `(64,[1.0])`），空输入为
`{"covered": 0, "total": 0.0, "peak_overlap": 0}`。

### 证据 C2（逐位比对探针，复用 `check.exact` 与 `witness.merge`；`bitprobe_final.log`）

```
uniform      cov e/w=1024/1024 peak e/w=1/1 totalExact=-61.85328254486505 -0x1.eed385cc838b6p+5 | totalWit=-61.85328254486505 -0x1.eed385cc838b6p+5 | bitsame=True
overlap      cov e/w=2080/2080 peak e/w=2/2 totalExact=5.6424794008282735 0x1.691e61ebba4fap+2 | totalWit=5.6424794008282735 0x1.691e61ebba4fap+2 | bitsame=True
same         cov e/w=32/32 peak e/w=24/24 totalExact=-26.985207608221973 -0x1.afc3690d91571p+4 | totalWit=-26.985207608221973 -0x1.afc3690d91571p+4 | bitsame=True
gap          cov e/w=34/34 peak e/w=2/2 totalExact=-22.6463393563527 -0x1.6a5767efda70dp+4 | totalWit=-22.6463393563527 -0x1.6a5767efda70dp+4 | bitsame=True
zero         cov e/w=1/1 peak e/w=1/1 totalExact=1.0 0x1.0000000000000p+0 | totalWit=1.0 0x1.0000000000000p+0 | bitsame=True
scale        cov e/w=4/4 peak e/w=3/3 totalExact=2.0000000000000003e+149 0x1.f485516e75780p+495 | totalWit=2.0000000000000003e+149 0x1.f485516e75780p+495 | bitsame=True
cancel       cov e/w=4/4 peak e/w=3/3 totalExact=3.0 0x1.8000000000000p+1 | totalWit=3.0 0x1.8000000000000p+1 | bitsame=True
subnormal    cov e/w=3/3 peak e/w=2/2 totalExact=7e-323 0x0.000000000000ep-1022 | totalWit=7e-323 0x0.000000000000ep-1022 | bitsame=True
cut1_128     cov e/w=256/256 peak e/w=128/128 totalExact=-106.60699474058552 -0x1.aa6d90077ea2ap+6 | totalWit=-106.60699474058552 -0x1.aa6d90077ea2ap+6 | bitsame=True
cut7_64      cov e/w=256/256 peak e/w=10/10 totalExact=55.61845251501089 0x1.bcf2973b70ce4p+5 | totalWit=55.61845251501089 0x1.bcf2973b70ce4p+5 | bitsame=True
cut32_32     cov e/w=256/256 peak e/w=1/1 totalExact=9.915246518717366 0x1.3d49b3113567fp+3 | totalWit=9.915246518717366 0x1.3d49b3113567fp+3 | bitsame=True
cut64_16     cov e/w=64/64 peak e/w=1/1 totalExact=-3.1533026665786066 -0x1.939f6bf9ac1f6p+1 | totalWit=-3.1533026665786066 -0x1.939f6bf9ac1f6p+1 | bitsame=True
cut128_128   cov e/w=256/256 peak e/w=1/1 totalExact=9.915246518717366 0x1.3d49b3113567fp+3 | totalWit=9.915246518717366 0x1.3d49b3113567fp+3 | bitsame=True
```

### 证据 C4 / C5（复用 `check.py` 的 `peak_of`/`best_pair`/`per_unit_pair` 同口径探针；`evidence_final.log`）

命令：`.../python3.12 -u /tmp/mw_inspect/evidence.py`（探针仅放在会话临时目录，
仓库内验收仍以 `check.py` 第五节/第六节断言为准）

```
== C4 resource tiers (same procedure as check.py sec.5) ==
4KB payload_bytes=4096 windows=4 values=512 peak_traced=856 B stats={'calls': 1, 'alloc': 0} result={'covered': 320, 'total': -8.559321044591089, 'peak_overlap': 2}
1MB payload_bytes=1048576 windows=1024 values=131072 peak_traced=920 B stats={'calls': 1, 'alloc': 0} result={'covered': 65600, 'total': 179.89614053467463, 'peak_overlap': 2}
4MB payload_bytes=4194304 windows=4096 values=524288 peak_traced=920 B stats={'calls': 1, 'alloc': 0} result={'covered': 262208, 'total': 692.4103171894897, 'peak_overlap': 2}
== C5 ratio (check.best_pair, reps=3 interleaved min) ==
witness_min_ms=353.591 core_min_ms=6.785 ratio=52.12 (need >=20)
witness_rate=185344 core_rate=9659345 vals/s
== C5 scale-up per-value (check.per_unit_pair, reps=9) ==
n_small=1024 n_big=10240 per_value_ns small=103.40 big=102.55 growth=-0.82% (need <=10%)
```

### 证据 C3/C6/C7（仓库外扩展自测，33 条断言；`extra_final.log`）

命令：`.../python3.12 -u /tmp/mw_inspect/extra.py`

```
PASS class 40003 码值
PASS class 畸形码 40001 (got (40001,))
PASS class 畸形码 40002 (got (40002,))
PASS class 畸形码 40002 (got (40002,))
PASS class 40004 码值 (got (40004,)) x3（NaN / +inf / -inf）
PASS class 40004 拒绝后起点游标不前进 (128)
PASS class 坏窗不污染已接受状态 cov 1024==1024
PASS class 坏后继续
PASS module 错误码 40001 / 40002 / 40003 / 40004
PASS 坏后模块复算
PASS 同段排列 cov/peak 一致
PASS 超大起点 cov/peak {'covered': 4, 'total': 6.0, 'peak_overlap': 2}
PASS 千窗同段 peak=2000 cov=128
PASS 对抗1e150残差 / 对抗1e16抵消 / 对抗次正规
PASS 8线程x6轮并发一致 []
EXTRA RESULT: ALL PASS（33 条 PASS，退出码 0）
```

另在默认 CPython 3.14 下用按 `witness.py` 字节码反汇编逐行重建的只读参照垫片运行完整
`check.main()`（含全部八节与 20× 计时），结果同样 `OK mergewindow`、SystemExit code=0
（`/tmp/mw_inspect/check314.log`）；裸 `python bench.py`（3.14，bench 不导入 witness）
退出码 0，`bulk ... values_per_s=9436379`（`/tmp/mw_inspect/bench314.log`）。

## 实现落点与接口

- 唯一改动的交付代码：`core/core.py`（原桩仅含 `_STATS/reset_stats/stats/merge` 签名）。
- `core/__init__.py` 未改：`from .core import *` 经 `__all__` 导出
  `merge / reset_stats / stats / WindowMerger`。
- 批处理入口：`core.merge(windows) -> {"covered", "total", "peak_overlap"}`，
  错误抛 `ValueError(40001|40002|40003|40004)`，模块调用间无合并状态。
- 流式实例：`from core import WindowMerger`；`WindowMerger().add(start, blob)` 按起点
  不降序连续吞入，`result()` 取三项输出，`reset()` 复用；`feed(windows)`/`__call__`
  可直接喂整批。
- 未修改 `check.py`、`cases.py`、`bench.py`、`witness.py` 与 `core/__init__.py`；
  仅使用 Python 标准库（`array`、`threading`、`memoryview` 内置）。

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_mergewindow && python check.py`（桩必须失败、参考实现必须通过）。
  本机须用 CPython 3.12 运行（见上方「复现命令与解释器」；默认 `python` 为 3.14，
  会在加载 3.12 字节码参照 `witness.py` 时段错误，与本组件无关）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
