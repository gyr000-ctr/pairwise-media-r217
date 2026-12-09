# 约束核对表：q25_sketchbias

每条约束都能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

本次交付只改动 `core/core.py`（实现），并新增仓库内补充断言 `verify_extra.py`；
`check.py`、`cases.py`、`bench.py`、`witness.py`、`core/__init__.py` 均未改动
（`git diff --name-only` 对上述文件为空）。

## 解释器约定（重要）

`witness.py` 内的只读参照是 **CPython 3.12** 的 marshal 字节码：在本机默认
`python`（/usr/bin/python3 → 3.14.4）下 `import witness` 会段错误（退出码 139，
日志为空），3.9/3.10 报 `bad marshal data`，3.11 无法完成加载；唯有
CPython 3.12（本机 uv 安装的 3.12.16）可安全加载并运行。题面验收命令按该参照
目标版本执行：

```bash
cd /home/gyr/feedback/uid77100/q25_sketchbias
PY312=/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12
$PY312 check.py            # 官方验收：末尾打印 OK sketchbias，退出码 0（连续 3 次）
$PY312 verify_extra.py     # 交付方补充的 117 项断言：ALL EXTRA CHECKS PASSED，退出码 0
$PY312 bench.py            # 指标打印
```

`core/core.py` 本身只使用标准库且版本无关：同一套 `verify_extra.py` 在默认
Python 3.14.4 下跳过字节码 witness 后 104 项断言全部通过（峰值更低、吞吐更高）；
官方 `check.py` 仅因只读 witness 的字节码版本与 3.14 不兼容而无法在 3.14 启动，
与本次实现无关。

## 约束逐条核对

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 同键重复（重复三轮、重复项任意交织、整体逆序）统计量不变；四项逐位相同且与顺序无关 | 固定 384 槽直索引 + 调用纪元去重 `core/core.py:38-45,68-114`（`gen[key]==ep` 即跳过，首次写入在 `104-113`）；升序 `math.fsum` 求和 `core/core.py:119-120`；升序严格大于定 top（同权重取小键）`core/core.py:122-130`；逐位签名 `verify_extra.py:54-58` | 官方 `check.py:129-141`（三轮 `base+base+base`、`order+tail+tail` 交织、逆序 n 校验，`verify` 容差比对）；补充 `verify_extra.py` 第二节形态4、第三节 30 条随机流 × 4 排列/逆序/重复交织的 `sig()` 逐位断言 | `$PY312 check.py` 三次均 `EXIT=0` 且末行 `OK sketchbias`（`check.py:134` 三轮、`:139` 交织未触发 FAIL）。`$PY312 verify_extra.py`：`PASS 形态4-公开dup重复三轮逐位相同`、`PASS 形态4-重复项任意交织逐位相同`、`PASS 30 条随机流 × 排列/逆序/重复交织全部逐位一致`、`ALL EXTRA CHECKS PASSED`（117 PASS）。另取证：公开 `dup` 含异值同键尾记录时，本实现与 witness 正序/逆序结果分别完全相等（正序 `ht_mean=2.0`、逆序 `200238.0`，见 `/tmp/sk_probe/oracle_nuance.py` 输出 `core==witness fwd: True  rev: True`）——严格"首次遭遇为准"与只读参照对齐；对载荷一致的重复流，本实现任意排列四项逐位不变 |
| C2 | 与只读参照相对误差 ≤1e-12（含 1e150 尺度与 1e16 近抵消），并与两条参照逐项一致 | 权重 `w=1.0/p`、加权取值 `t=val/p` 入 `array('d')` 槽 `core/core.py:109-113`；`math.fsum` 确定性精确求和 `core/core.py:119-121`；返回 `ht_mean=x_total/w_total` `core/core.py:132-137` | 官方 `check.py:71-89` 第二条参照 `exact()`（首次建表 + 按键升序 `math.fsum`）、`check.py:107-110` `both()` 同时比对 `exact` 与 `witness.summarize`；精度段 `check.py:143-145` 跑 `scale/cancel`；补充 `verify_extra.py:80-124` Fraction 精确有理预言机、第二节形态5/6、第三节模糊 | 官方：`scale`、`cancel` 经 `both()` 双参照比对通过（check 退出 0）。`verify_extra.py` 原始指标：`max_public_rel_w = 0.0`、`max_public_rel_mean = 1.1245963604941597e-16`、`max_fuzz_rel = 1.4253033152792225e-15`（限 1e-12）；`形态5-公开scale与Fraction预言机逐位相同`、`形态6-公开cancel与Fraction预言机逐位相同`。与字节码 witness：6 个公开用例 5 个四项逐位相同，`skew` 的 `ht_mean` 仅差 1 ULP（`got=-0.49360955789387079` vs witness `-0.49360955789387073`，rel=1.1e-16），w_total 全部逐位相同；`公开/skew 与 witness 浮点逐项在 1e-12 内 ... rel=1.12e-16` PASS |
| C3 | 概率越界 / NaN 概率 / 非有限取值 / 键越界各返回唯一错误编号，之后仍可继续；校验优先级与契约一致 | 校验顺序 `core/core.py:84-102`：键类型/范围 → `ValueError(40004)`（`:88-94`）；`p != p` → `40002`（`:95-97`）；`p <= 0.0 or p > 1.0` → `40001`（`:98-99`，覆盖 0、-0.0、负、>1、±inf）；`val != val or val == inf or val == -inf` → `40003`（`:100-102`）。坏调用在 `with _lock` 内抛出即释放锁，纪元 `_epoch` 单调递增使下次调用使用全新槽标记（`:66-71`），无残留 | 官方 `check.py:147-169` 9 条畸形（384/-1 键、NaN p、p=0/-0.5/1.5、NaN/±Inf val）逐条断言 `ValueError.args[0]==code`，随后 `both(good,"坏输入之后复算")`；补充 `verify_extra.py` 第四节 16 条矩阵（含多命中优先级 `(384,nan,nan)→40004`、`(0,nan,nan)→40002`、尾部畸形中断、连续坏调用后恢复） | `$PY312 check.py` 退出 0（`check.py:160-168` 任何错误码不符都会 `FAIL 畸形上报错误码...` 并 exit 1）。`verify_extra.py`：16 行 `PASS 畸形 ... -> ValueError(xxxx)` 全部通过，含 `PASS 有效前缀后尾部畸形返回 40004`、`PASS 坏输入之后入口仍可继续且结果正确 n=... top=...`、`PASS 多次坏调用后正常调用不受污染` |
| C4 | 约 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，统计表新增分配 0 次、复用、不逐条保存 | 统计表模块导入时一次性分配并永久复用：`_gen=[0]*384`（`:38`）、`_w/_t=array("d",[0.0])*384` 预分配 C double 缓冲（`:40-42`，槽写入不长期保留 Python float 对象）；调用内只写固定 384 槽与标量，无逐条 append、无 dict 增长、无每调用建表；`_STATS["alloc"]` 恒 0（`:34,48-56`） | 官方 `check.py:171-179`：`peak_of`（`tracemalloc` start/reset_peak/调用/get/stop，`:112-118`）对 `gen_items(170/43690/174762)` 三档断言 `peak > 4096` 即 FAIL，随后 `core.stats()["alloc"] != 0` 即 FAIL；补充 `verify_extra.py` 第五节同口径复测 | 用 check 自己的助手 `check.peak_of` 测得（`/tmp/sk_probe/check_metrics.py` 原始输出）：`OFFICIAL peak_of 4KB n=170 peak_bytes=3296`、`1MB n=43690 peak_bytes=3456`、`4MB n=174762 peak_bytes=3456`（均 ≤4096）；`OFFICIAL core.stats()= {'calls': 3, 'alloc': 0}`。`verify_extra.py` 同口径：`peaks = {'4KB': 3456, '1MB': 3488, '4MB': 3488}` 且三行 `PASS ... ≤ 4096 B`、`PASS 统计表新增分配计数 alloc=0`。Python 3.14 下复测峰值 2996 B |
| C5 | 吞吐 ≥ 只读参照 20 倍；单核 ≥30 万条/s；规模放大 10 倍每条耗时涨幅 ≤10% | 热路径为 O(1) 直索引查重 + 极简校验，无哈希表、无线性扫描、无 Fraction/对象分配（除法仅对每键首次记录执行，`core/core.py:104-113`）；汇总仅 384 槽两次 `fsum`（`:119-130`） | 官方 `check.py:181-201`：`best_pair` 交错 min-of-3 比 `witness.summarize`（慢参照=现状实现，线性查重+Fraction）与本实现，`ratio<20` 即 FAIL；`per_unit_pair` 9 轮交错比 8192 vs 81920 每条耗时，`t_big > 1.1*t_small` 即 FAIL；`bench.py:19-28` 打印 bulk 最优吞吐（题面 30 万/s 指标） | 官方口径（`check.best_pair` 原函数）：`OFFICIAL best_pair(reps=3): witness_ms=14.0931 core_ms=0.5015 ratio=28.103`（≥20）。`verify_extra.py`：`PASS bulk 单核最优吞吐 16299503 条/s ≥ 300000（单次最优 0.501 ms）`、`PASS 交错 min-of-3 ... = 28.22× ≥ 20×`、min-of-11 `ratio=27.08x`；缩放 `OFFICIAL per_unit_pair: small_ns=60.37 big_ns=55.70 growth=0.9227`（即 -7.7%，≤+10%）；`bench.py` 原始行 `bulk reports=8192 reports_per_s=16557757`（三次官方运行分别 16557757/16795730/16663887）。3.14 下 core 吞吐约 21.9M/s |
| C6 | 连续 50 轮结果一致、峰值不增长；8 线程并发结果一致 | 模块级单表 + 每调用单调纪元隔离 + `threading.Lock` 包住整个消费与汇总（`core/core.py:45,68`），并发调用串行使用同一复用表；返回的是新建 dict 与 Python 标量，不引用表内可变槽 | 官方 `check.py:203-211` 50 轮 `verify(...,exp)` + 前后 `peak_of` 差值 ≤1024；`check.py:213-240` 8 线程 Barrier 跑 uniform/skew/dup/wide 四文档各 2 轮并在主线程复算；补充 `verify_extra.py` 第七节（50 轮位签名+耗时中位数+峰值）、第八节（同 8 线程矩阵 + 8 线程共享同一 8192 流各 4 轮位级比对） | `$PY312 check.py` 三次退出 0（50 轮与并发段任一不符会 `FAIL 重复轮次`/`FAIL 并发不一致` 并 exit 1）。`verify_extra.py`：`PASS 50 轮结果逐位一致且贴高精度参照`、`PASS 50 轮后峰值 800 B 相对首轮 800 B 增长 ≤1024 B`、`PASS 50 轮耗时中位数 ... 0.245 ms / 0.246 ms，无退化`；`PASS 8 线程 × 4 文档矩阵并发结果与单线程高精度参照一致`、`PASS 8 线程并发消费同一条 8192 流（各持迭代器）×4 轮全部逐位一致` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续（同 C3 的验收侧口径） | 同 C3；错误一律 `raise ValueError(代码)`（`core/core.py:92-102`），不返回错误字典、不吞异常；调用间无共享可变残留（纪元 + 锁 + 每次新建结果 dict） | 官方 `check.py:159-168` 精确匹配 `e.args[0]`；`check.py:169` `both(good,"坏输入之后复算")`；补充 `verify_extra.py` 第四节恢复断言与第九节 `from core import summarize` 直调冒烟 | 官方三次运行均 `OK sketchbias`（含 `check.py:169` 坏输入后复算与 `:240` 并发后复算）。补充脚本 `PASS from core import summarize 直调正确 -> {'n': 2, 'w_total': 3.0, 'ht_mean': 3.0, 'top_key': 1}；stats={'calls': 1, 'alloc': 0}`；`verify_extra.py` 总计 `117` 条 `PASS`、`ALL EXTRA CHECKS PASSED` |

## 八类形态覆盖对照

题面八类形态在官方 `check.py` 与补充脚本中的落点：

1. 等概率 → `cases.items("uniform")`（check 一）；`verify_extra` 形态1（3000 条 + 97 键干净基集排列逐位）。
2. 概率跨度 1e-6 到 1 → `cases.items("skew")`（概率取 `(1e-6,1e-4,0.01,0.25,1.0)`）；补充形态2 另用 `[1e-6,3e-6,1e-5,1e-4,1e-3,1e-2,0.1,0.25,0.5,0.75,1.0]` 端点对数跨度 + 5000 条混排。
3. 单条 → `cases.items("single")` = `[(17,3.5,0.125)]`，期望 `{n:1,w_total:8.0,ht_mean:3.5,top_key:17}`，与 witness 逐位相同。
4. 同键重复 → `cases.items("dup")`（300 条 `i%5` + 异值同键尾记录验证首次为准）；补充每键 1000 次完全重复与随机交织。
5. 1e150 混排 → `cases.items("scale")` + 补充形态5（8 条含 `1e150/-1e150/5e149/-5e149` 与 p=1e-6/0.01 混排、随机打乱），与 Fraction 预言机逐位相同。
6. 1e16 近抵消 → `cases.items("cancel")` + 补充形态6（含 `1e16` 与 `-(1e16-2)` 的 2 ULP 残差、加权层 `1e16/0.5` 与 `-2e16/0.5` 抵消），与 Fraction 预言机逐位相同。
7. 次正规 → 官方 `cases.items("tiny")` 通过；补充形态7 使用真实次正规值 `5e-324`、`1e-320`、`1.23456789e-315` 及其成对抵消，结果有限且贴预言机；另测次正规概率 `5e-324` 调用不崩溃。
8. 空输入 → `core.summarize(iter([]))` 精确返回 `{n:0,w_total:0.0,ht_mean:0.0,top_key:-1}`（check 一末 + 补充形态8）。

## 设计说明：top_key 平局规则

`core/core.py` 契约文档（即任务脚手架 `core/__init__.py` 同包文档）规定"权重最大的键
（同权重取小键）"，官方第二条参照 `check.exact` 也按键升序扫描、严格 `>` 实现同一规则；
本实现据此在升序扫描中取严格更大者（`core/core.py:122-130`），保证 top_key 与注入顺序
无关。字节码 witness 的慢实现按"首次插入顺序 + 严格 `>`"定平局，在**键乱序且权重完全
相等**的人工构造流上其 top_key 会随顺序变化（已用 384 键 wide 式流取证）；但官方
`check.py` 全部语料的首次出现顺序都使"首个最大权重键 = 最小最大权重键"，故本实现与
两条参照在所有验收语料上逐项一致（6 个公开用例 top 全部相同），同时满足题面"整体逆序下
四项逐位相同"的顺序无关要求。

## 复跑命令汇总

```bash
cd /home/gyr/feedback/uid77100/q25_sketchbias
PY=/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12
$PY check.py            # 官方验收（功能+精度+资源+边界+性能+稳定性+并发+bench），期望末行 OK sketchbias
$PY verify_extra.py     # 补充 117 项断言，期望末行 ALL EXTRA CHECKS PASSED，退出码 0
$PY bench.py            # 指标：各 case ms/alloc 与 bulk reports_per_s
```

最近一次官方验收原始输出（`$PY check.py`，连续 3 次退出码均为 0）：

```
case=uniform reports=4000 keys=97 alloc=0 ms=0.248 n=97 mean=-0.55346218128157698 w=97 top=0
case=skew reports=4000 keys=211 alloc=0 ms=0.246 n=211 mean=-0.44946233004470115 w=43424410 top=0
case=dup reports=301 keys=5 alloc=0 ms=0.028 n=5 mean=2 w=10 top=0
case=wide reports=384 keys=384 alloc=0 ms=0.069 n=384 mean=96.063926940639263 w=1533 top=6
case=cancel reports=4 keys=4 alloc=0 ms=0.013 n=4 mean=-0.25 w=4 top=0
bulk reports=8192 reports_per_s=16557757
done
OK sketchbias
```

## 约定

- 只允许使用 Python 标准库；本实现仅使用 `math`、`threading`、`array`（均标准库），无第三方依赖。
- 验收命令：`cd q25_sketchbias && python check.py`（在装有 CPython 3.12 的环境中即上述命令；
  桩实现会在 `core.summarize` 抛 `NotImplementedError`，参照实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出；本核对表中的性能/内存数字另由
  `verify_extra.py` 与直接调用 `check.best_pair/check.peak_of/check.per_unit_pair`
  的取证脚本产生，方法与官方完全一致。
