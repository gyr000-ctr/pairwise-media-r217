# 约束核对表：q25_accumfp

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

实现只落在 `core/core.py`；`check.py` / `cases.py` / `witness.py` 未改动。
运行环境说明：`witness.py` 的字节码载荷只在 CPython 3.12 上可加载（3.10 报
`bad marshal data`，3.14 加载即段错误），因此下面的验收命令用 3.12 解释器；
`core` 本身不依赖版本，3.14 下亦可用（见 C8 行）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 任意分段方式（整块/融合/插空段/逐值/随机 1000 组）结果一致 | `core.accumulate`（`math.fsum` 全量正确舍入，`core/core.py:135`）；有状态 `Accumulator.feed/result`（`core/core.py:201`、`252`） | `check.py:150-163`（uniform/skewed/ragged/single × asis/fuse/zeros/pervalue/random 2/7/1000） | `python3.12 check.py` → `OK accumfp`；`evidence.py` → `C1 seven cases x five regroupings (1000 random cuts) + streaming instance: all bit-identical` |
| C2 | 与只读参照逐项相对误差 ≤1e-12 | `core._exact_sum`（`core/core.py:121`）、`core.accumulate` 的 `abs_sum`（`core/core.py:149`） | `check.py:208-214`（cancel/subnormal/huge × asis/pervalue/fuse，同时比 `exact` 与 `witness`） | `evidence.py` → `C2 worst relative error vs witness/exact over 8 cases x 5 regroupings: 0`（逐位相等） |
| C3 | 空输入与零长段返回全零，不报错 | `core.accumulate`（`core/core.py:146-155`，`n=0` 走 `mean=0.0`） | `check.py:196-200` | `evidence.py` → `C3 empty: {'n': 0, 'sum': 0.0, 'mean': 0.0, 'abs_sum': 0.0} zero-seg: {'n': 0, 'sum': 0.0, 'mean': 0.0, 'abs_sum': 0.0}` |
| C4 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB，工作缓冲新增分配 0 次 | `core.accumulate` 只按引用二次遍历（`core._materialize` `core/core.py:81`、`core._stream` `core/core.py:76`），无工作缓冲分配 | `check.py:216-228` | `evidence.py` → `C4 values=512 peak_bytes=720 alloc=0`、`values=131072 peak_bytes=720 alloc=0`、`values=524288 peak_bytes=720 alloc=0` |
| C5 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍吞吐下降 ≤10% | 热路径为 C 实现 `math.fsum`（`core/core.py:121-149`） | `check.py:231-251` | `python3.12 check.py` → `OK accumfp`；`evidence.py` → `C5 witness_ms=180.3 core_ms=4.980 ratio=36.2x core_values_per_s=13159586`、`C5 per_value_ns 1x=19.06 10x=19.39 rise=1.8%`；`bench.py` → `bulk segments=8 values=65536 values_per_s=12723888` |
| C6 | 8 线程并发结果与单线程逐项一致 | `core.accumulate` / `Accumulator` 全部状态为局部或实例私有，模块仅 `_STATS` 以整数自增 | `check.py:253-278` | `python3.12 check.py` → `OK accumfp`；`evidence.py` → `C6 threads=8 rounds=20 errors=0` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core.accumulate` 40001 `core/core.py:85`、40002 `core/core.py:100`、40003 `core/core.py:127/132/147`、40004 `core/core.py:103`；`Accumulator.feed` 同编号（`core/core.py:206/209/219`，先校验后提交） | `check.py:170-192` | `python3.12 check.py` → `OK accumfp`；`evidence.py` → `C7 all four codes exact, accumulate() usable after each bad input` |
| C8 | （补充）`core` 不绑定解释器版本，3.14 下可直接导入调用 | `core/core.py` 仅用 `math`/`itertools` 标准库 | 手工 `python -c` 冒烟（默认解释器为 3.14.4） | `python -c "import core, array; print(core.accumulate([array.array('d',[1.0,2.0,3.0]).tobytes()]))"` → `{'n': 3, 'sum': 6.0, 'mean': 2.0, 'abs_sum': 6.0}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_accumfp && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 复现命令

```bash
cd q25_accumfp
/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12 check.py
/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12 bench.py
/home/gyr/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12 evidence.py   # C1-C7 原始行
```
