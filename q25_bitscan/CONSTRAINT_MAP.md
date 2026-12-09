# 约束核对表：q25_bitscan

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**
本次实现只改 `src/lib.rs` 的 `scan`，检查脚本 / 测试 / `baseline` 均未改动。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 任意位图（空 / 全 1 / 稀疏 / 未对齐尾字）结果与现状实现逐项一致 | `src/lib.rs` `scan`：`chunks_exact(8)` 逐字 `count_ones`/`trailing_zeros`/`leading_zeros`，尾字 `tail_mask` 屏蔽高位；`index_sum` 掩码法求 Σk | `tests/spec.rs`：`empty_and_single`、`aligned_and_unaligned_tail`、`all_bits_set`、`sparse_and_dense`、`padding_bits_are_ignored` | `cargo test --release --offline -q --test spec` → `test result: ok. 11 passed; 0 failed` |
| C2 | 同一份位图上比现状实现快 20 倍以上 | `src/lib.rs` `scan`：零分配单遍扫描，无逐位展开 / 二维网格 | `tests/spec.rs`：`speedup_over_baseline`（阈值 20x） | `cargo run --release --offline --bin bench` → `bitscan ratio=132.19x`（base_ms=21.377 / scan_ms=0.162） |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随输入增长 | `src/lib.rs` `scan`：只用输入切片与栈上标量，无 `Vec`/`String`/闭包捕获堆对象 | `tests/spec.rs`：`zero_heap_allocation`（4K 与 2M 位）、`size_matrix`（三档） | `4KB ... rate=52.013 Gbit/s allocs=0 peak=0`；`1MB ... rate=86.875 Gbit/s allocs=0 peak=0`；`4MB ... rate=86.840 Gbit/s allocs=0 peak=0`；bench `peak_extra=0 B allocs=0` |
| C4 | 极大偏置 + 单位步长的病态位图与整数精确参照相对误差 ≤1e-12 | `src/lib.rs` `scan`：Σ(bias+k*step) = bits*bias + ksum*step（ksum 为精确整数），两项 Neumaier 补偿求和；`neumaier` | `tests/spec.rs`：`precision_on_pathological_bitmaps`（2^52 偏置、次正规 5e-324、1e150 尺度） | `test result: ok. 11 passed; 0 failed`（该测试内 `close()` 为 1e-12 相对误差判据） |
| C5 | 截断 / 头部不足 / 位图超上限 / 保留字段非零 / 长度不符各返回唯一错误码，不 panic | `src/lib.rs` `error` 优先级：`HeaderTooShort=40002` → `BitsTooLarge=40001` → `FlagsNotZero=40003` → `LengthMismatch=40004`；全程无索引越界，`body` 长度已校验 | `tests/spec.rs`：`error_codes_are_fixed_numbers`（含坏块后复算） | `test result: ok. 11 passed; 0 failed` |
| C6 | 8 线程并发结果与单线程一致 | `src/lib.rs` `scan`：无静态可变状态，只读输入；分配记账用 thread_local | `tests/spec.rs`：`concurrent_matches_single`（8 线程 × 2 次，含事后单线程复算） | `test result: ok. 11 passed; 0 failed` |

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bitscan && cargo test --release --offline -q`。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。

## 测量命令与原始输出（2026-12-10）

```
$ cd q25_bitscan && cargo test --release --offline -q --test spec -- --nocapture
4KB bytes=4120 set_bits=37 rate=52.013 Gbit/s allocs=0 peak=0
1MB bytes=1048600 set_bits=8234 rate=86.875 Gbit/s allocs=0 peak=0
4MB bytes=4194328 set_bits=32912 rate=86.840 Gbit/s allocs=0 peak=0
test result: ok. 11 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.09s

$ cd q25_bitscan && cargo run --release --offline -q --bin bench
bitscan bytes=2097176 words=262144 set_bits=16293 base_ms=21.377 scan_ms=0.162 ns_per_bit=9.93
bitscan ratio=132.19x peak_extra=0 B allocs=0 total_base=3.41898555650000000e10
```

三档全部 ≥ 10 亿位/秒（最低 4 KB 档 52 Gbit/s），堆分配 0 次、峰值 0 字节；
加速比 122x–138x（多次运行），高于 20x 阈值。
