use std::time::Instant;

use q25_bitscan::{baseline, measure, scan, Code, Report, MAX_BITS};

// ---- 造位图（只给测试与基准脚本用） ----

fn bitmap(bits: usize, bias: f64, step: f64, mut set: impl FnMut(usize) -> bool) -> Vec<u8> {
    let nwords = (bits + 63) / 64;
    let mut out = Vec::with_capacity(24 + nwords * 8);
    out.extend_from_slice(&(bits as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&bias.to_le_bytes());
    out.extend_from_slice(&step.to_le_bytes());
    let mut words = vec![0u64; nwords];
    for k in 0..bits {
        if set(k) {
            words[k / 64] |= 1u64 << (k % 64);
        }
    }
    for w in words {
        out.extend_from_slice(&w.to_le_bytes());
    }
    out
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn sparse(bits: usize, one_in: u64, seed: u64, bias: f64, step: f64) -> Vec<u8> {
    let mut st = seed | 1;
    bitmap(bits, bias, step, |_k| xorshift(&mut st) % one_in == 0)
}

fn close(a: f64, b: f64) -> bool {
    (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1e-300)
}

fn same(a: Report, b: Report, tag: &str) {
    assert_eq!(a.bits, b.bits, "{} 置位数不一致", tag);
    assert_eq!(a.first, b.first, "{} 最小下标不一致", tag);
    assert_eq!(a.last, b.last, "{} 最大下标不一致", tag);
    assert!(close(a.total, b.total), "{} 总和 {} 与 {} 不一致", tag, a.total, b.total);
}

fn code_of(data: &[u8]) -> u32 {
    match scan(data) {
        Err(c) => c as u32,
        Ok(r) => panic!("期望报错，实际返回 {:?}", r),
    }
}

// ---- 一、任意位图 ----

#[test]
fn empty_and_single() {
    let d = bitmap(0, 3.0, 1.0, |_k| true);
    assert_eq!(scan(&d).unwrap(), Report { bits: 0, first: -1, last: -1, total: 0.0 });
    let one = bitmap(200, 5.0, 0.5, |k| k == 137);
    let got = scan(&one).unwrap();
    assert_eq!(got, Report { bits: 1, first: 137, last: 137, total: 73.5 });
    same(got, baseline(&one).unwrap(), "单个置位");
}

#[test]
fn aligned_and_unaligned_tail() {
    for bits in [1usize, 63, 64, 65, 127, 128, 129, 1000, 4096] {
        let d = bitmap(bits, -3.5, 0.25, |k| k % 7 == 0);
        same(scan(&d).unwrap(), baseline(&d).unwrap(), &format!("位数 {}", bits));
    }
}

#[test]
fn all_bits_set() {
    for bits in [64usize, 65, 192] {
        let d = bitmap(bits, 1.0, 1.0, |_k| true);
        let got = scan(&d).unwrap();
        assert_eq!(got.bits, bits as u64);
        assert_eq!(got.first, 0);
        assert_eq!(got.last, bits as i64 - 1);
        same(got, baseline(&d).unwrap(), "全 1");
    }
}

#[test]
fn sparse_and_dense() {
    let s = sparse(65536, 97, 7, 0.5, 0.125);
    same(scan(&s).unwrap(), baseline(&s).unwrap(), "稀疏");
    let d = bitmap(65536, 2.0, -0.5, |k| k % 3 != 0);
    same(scan(&d).unwrap(), baseline(&d).unwrap(), "稠密");
}

#[test]
fn padding_bits_are_ignored() {
    // 声明 100 位，但尾字高位全 1，必须被忽略
    let mut d = bitmap(100, 1.0, 1.0, |k| k % 5 == 0);
    let last = d.len() - 8;
    d[last..].copy_from_slice(&u64::MAX.to_le_bytes());
    same(scan(&d).unwrap(), baseline(&d).unwrap(), "尾字高位");
    assert_eq!(scan(&d).unwrap().last, 99);
}

// ---- 二、错误码 ----

#[test]
fn error_codes_are_fixed_numbers() {
    assert_eq!(Code::BitsTooLarge as u32, 40001);
    assert_eq!(Code::HeaderTooShort as u32, 40002);
    assert_eq!(Code::FlagsNotZero as u32, 40003);
    assert_eq!(Code::LengthMismatch as u32, 40004);

    assert_eq!(code_of(&[]), 40002);
    assert_eq!(code_of(&[0u8; 23]), 40002);

    let mut big = bitmap(64, 1.0, 1.0, |k| k == 3);
    let over = (MAX_BITS as u32) + 1;
    big[0..4].copy_from_slice(&over.to_le_bytes());
    assert_eq!(code_of(&big), 40001);

    let mut flags = bitmap(64, 1.0, 1.0, |k| k == 3);
    flags[4] = 1;
    assert_eq!(code_of(&flags), 40003);

    let trunc = bitmap(128, 1.0, 1.0, |k| k == 3);
    assert_eq!(code_of(&trunc[..trunc.len() - 1]), 40004);

    let mut extra = bitmap(64, 1.0, 1.0, |k| k == 3);
    extra.push(0);
    assert_eq!(code_of(&extra), 40004);

    // 坏块之后同一入口仍可用
    let good = bitmap(64, 1.0, 1.0, |k| k == 3);
    assert_eq!(scan(&good).unwrap().bits, 1);
}

// ---- 三、精度 ----

#[test]
fn precision_on_pathological_bitmaps() {
    // 极大偏置 2^52 加单位步长：逐项累加会把后面的 +k 全部吃掉
    let bits = 1usize << 20;
    let d = bitmap(bits, 4503599627370496.0, 1.0, |k| k % 3 == 0);
    let got = scan(&d).unwrap();
    // 整数精确参照：逐位置取值都是整数，用 i128 精确求和后一次舍入
    let mut exact: i128 = 0;
    let mut n = 0i128;
    for k in 0..bits {
        if k % 3 == 0 {
            let v = 4503599627370496.0f64 + (k as f64) * 1.0;
            exact += v as i128;
            n += 1;
        }
    }
    assert_eq!(got.bits, n as u64);
    let want = exact as f64;
    assert!(close(got.total, want), "偏置位图总和 {} 与精确参照 {} 不一致", got.total, want);

    // 次正规步长
    let sub = bitmap(4096, 0.0, 5e-324, |k| k % 5 == 0 && k > 0);
    let got2 = scan(&sub).unwrap();
    let want2 = (0..4096usize)
        .filter(|k| k % 5 == 0 && *k > 0)
        .map(|k| (k as f64) * 5e-324)
        .sum::<f64>();
    assert!(close(got2.total, want2), "次正规总和 {} 与 {} 不一致", got2.total, want2);

    // 1e150 尺度混排
    let huge = bitmap(2048, 1e150, 1e140, |k| k % 11 == 0);
    same(scan(&huge).unwrap(), baseline(&huge).unwrap(), "1e150");
}

// ---- 四、资源：单次调用零堆分配 ----

#[test]
fn zero_heap_allocation() {
    let small = sparse(4096, 53, 11, 1.0, 0.5);
    let big = sparse(1 << 21, 53, 13, 1.0, 0.5);
    let (r0, m0) = measure(|| scan(&small).unwrap());
    assert!(r0.bits > 0);
    assert_eq!(m0.allocs, 0, "小位图的堆分配次数 {} 不是 0", m0.allocs);
    assert_eq!(m0.peak, 0, "小位图的分配峰值 {} 不是 0", m0.peak);
    let (r1, m1) = measure(|| scan(&big).unwrap());
    assert!(r1.bits > 0);
    assert_eq!(m1.allocs, 0, "大位图的堆分配次数 {} 不是 0", m1.allocs);
    assert_eq!(m1.peak, 0, "大位图的分配峰值 {} 不是 0", m1.peak);
}

// ---- 五、吞吐：同一份位图上比现状实现快 20 倍以上 ----

#[test]
fn speedup_over_baseline() {
    let d = sparse(1 << 24, 1024, 29, 0.5, 0.25);
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    let mut got = Report { bits: 0, first: -1, last: -1, total: 0.0 };
    for _ in 0..3 {
        let t0 = Instant::now();
        got = scan(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
    }
    same(got, base, "性能档");
    assert!(got.bits > 1000, "性能档置位数太少");
    let ratio = tb / tn.max(1e-9);
    assert!(
        ratio >= 20.0,
        "加速比 {:.2}x 未到 20x（现状 {:.3} ms，当前 {:.3} ms）",
        ratio,
        tb * 1e3,
        tn * 1e3
    );
}

// ---- 六、规模矩阵：约 4 KB / 1 MB / 4 MB 三档，每档都看吞吐与分配 ----

#[test]
fn size_matrix() {
    for (name, bits) in [("4KB", 32_768usize), ("1MB", 8_388_608), ("4MB", 33_554_432)] {
        let d = sparse(bits, 1024, 31, 0.5, 0.25);
        let t0 = Instant::now();
        let (rep, mem) = measure(|| scan(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        assert!(rep.bits > 0, "{} 档没有置位", name);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
        assert!(dt < 0.5, "{} 档单次调用耗时 {:.3} ms 过长", name, dt * 1e3);
        println!(
            "{} bytes={} set_bits={} rate={:.3} Gbit/s allocs={} peak={}",
            name,
            d.len(),
            rep.bits,
            (bits as f64 / dt) / 1e9,
            mem.allocs,
            mem.peak
        );
    }
}

// ---- 七、并发 ----

#[test]
fn concurrent_matches_single() {
    let blocks: Vec<Vec<u8>> = (0..4u64)
        .map(|k| sparse(1 << 18, 61, 17 + k, 0.25 * k as f64, 0.5))
        .collect();
    let single: Vec<Report> = blocks.iter().map(|d| scan(d).unwrap()).collect();
    let results: Vec<Vec<Report>> = std::thread::scope(|s| {
        let mut handles = Vec::new();
        for k in 0..8usize {
            let blocks = &blocks;
            handles.push(s.spawn(move || {
                let mut got = Vec::new();
                for r in 0..2 {
                    got.push(scan(&blocks[(k + r) % blocks.len()]).unwrap());
                }
                got
            }));
        }
        handles.into_iter().map(|h| h.join().expect("线程 panic")).collect()
    });
    for (k, got) in results.into_iter().enumerate() {
        for (r, rep) in got.iter().enumerate() {
            same(*rep, single[(k + r) % single.len()], &format!("线程 {}", k));
        }
    }
    for (d, exp) in blocks.iter().zip(single.iter()) {
        same(scan(d).unwrap(), *exp, "并发后复算");
    }
}
