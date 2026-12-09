//! 稀疏位图扫描：现状实现与待提速的高频调用段入口。
//!
//! 位图布局：24 字节头（位数 u32 LE、保留字段 u32 LE、偏置 f64 LE、步长 f64 LE），
//! 随后是 ceil(位数/64) 个小端 u64 字。第 k 位被置位时该位贡献的取值是
//! bias + (k as f64) * step；超出声明位数的尾字高位一律忽略。

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

// ---- 堆分配观测：记录本线程的新增峰值与分配次数 ----

thread_local! {
    static LIVE: Cell<isize> = const { Cell::new(0) };
    static PEAK: Cell<isize> = const { Cell::new(0) };
    static ALLOCS: Cell<u64> = const { Cell::new(0) };
}

pub struct Tracker;

unsafe impl GlobalAlloc for Tracker {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = System.alloc(layout);
        if !p.is_null() {
            count();
            bump(layout.size() as isize);
        }
        p
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout);
        shrink(layout.size() as isize);
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let p = System.realloc(ptr, layout, new_size);
        if !p.is_null() {
            count();
            bump(new_size as isize - layout.size() as isize);
        }
        p
    }
}

fn count() {
    let _ = ALLOCS.try_with(|c| c.set(c.get() + 1));
}

fn bump(d: isize) {
    let _ = LIVE.try_with(|live| {
        let n = live.get() + d;
        live.set(n);
        let _ = PEAK.try_with(|peak| {
            if n > peak.get() {
                peak.set(n);
            }
        });
    });
}

fn shrink(d: isize) {
    let _ = LIVE.try_with(|live| live.set(live.get() - d));
}

#[global_allocator]
static GLOBAL: Tracker = Tracker;

/// 一次调用的分配记账。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mem {
    pub peak: usize,
    pub allocs: u64,
}

/// 在闭包执行期间记录本线程的新增分配峰值与分配次数。
pub fn measure<R>(f: impl FnOnce() -> R) -> (R, Mem) {
    let base = LIVE.with(|c| c.get());
    PEAK.with(|p| p.set(base));
    ALLOCS.with(|c| c.set(0));
    let r = f();
    let peak = PEAK.with(|p| p.get());
    let allocs = ALLOCS.with(|c| c.get());
    (r, Mem { peak: (peak - base).max(0) as usize, allocs })
}

// ---- 错误码 ----

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Code {
    /// 头部声明的位数超过 33554432。
    BitsTooLarge = 40001,
    /// 头部不足 24 字节。
    HeaderTooShort = 40002,
    /// 保留字段非零。
    FlagsNotZero = 40003,
    /// 字数据的长度与声明的位数不一致。
    LengthMismatch = 40004,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Report {
    pub bits: u64,
    pub first: i64,
    pub last: i64,
    pub total: f64,
}

pub const MAX_BITS: usize = 33_554_432;

fn header(data: &[u8]) -> Result<(usize, f64, f64), Code> {
    if data.len() < 24 {
        return Err(Code::HeaderTooShort);
    }
    let nbits = u32::from_le_bytes([data[0], data[1], data[2], data[3]]) as usize;
    let flags = u32::from_le_bytes([data[4], data[5], data[6], data[7]]);
    let bias = f64::from_le_bytes([
        data[8], data[9], data[10], data[11], data[12], data[13], data[14], data[15],
    ]);
    let step = f64::from_le_bytes([
        data[16], data[17], data[18], data[19], data[20], data[21], data[22], data[23],
    ]);
    if nbits > MAX_BITS {
        return Err(Code::BitsTooLarge);
    }
    if flags != 0 {
        return Err(Code::FlagsNotZero);
    }
    if data.len() != 24 + ((nbits + 63) / 64) * 8 {
        return Err(Code::LengthMismatch);
    }
    Ok((nbits, bias, step))
}

fn kahan(acc: &mut f64, comp: &mut f64, x: f64) {
    let t = *acc + x;
    if acc.abs() >= x.abs() {
        *comp += (*acc - t) + x;
    } else {
        *comp += (x - t) + *acc;
    }
    *acc = t;
}

/// 现状实现：先把位图整体展开成逐位表，再铺成二维网格，最后整表求和。
pub fn baseline(data: &[u8]) -> Result<Report, Code> {
    let (nbits, bias, step) = header(data)?;
    let nwords = (nbits + 63) / 64;
    let body = &data[24..];
    let mut flat: Vec<u8> = Vec::with_capacity(nbits);
    for w in 0..nwords {
        let word = u64::from_le_bytes([
            body[w * 8],
            body[w * 8 + 1],
            body[w * 8 + 2],
            body[w * 8 + 3],
            body[w * 8 + 4],
            body[w * 8 + 5],
            body[w * 8 + 6],
            body[w * 8 + 7],
        ]);
        for b in 0..64usize {
            flat.push(((word >> b) & 1) as u8);
        }
    }
    let mut grid: Vec<Vec<(u32, f64)>> = Vec::with_capacity(nwords);
    for w in 0..nwords {
        let mut row: Vec<(u32, f64)> = Vec::new();
        for b in 0..64usize {
            let k = w * 64 + b;
            if k >= nbits {
                break;
            }
            if flat[k] == 1 {
                let kf = k as f64;
                row.push((k as u32, bias + kf * step));
            }
        }
        grid.push(row);
    }
    let mut bits = 0u64;
    let mut first: i64 = -1;
    let mut last: i64 = -1;
    let mut total = 0.0f64;
    let mut comp = 0.0f64;
    for row in grid.iter() {
        for &(k, v) in row.iter() {
            bits += 1;
            if first < 0 {
                first = k as i64;
            }
            last = k as i64;
            kahan(&mut total, &mut comp, v);
        }
    }
    Ok(Report { bits, first, last, total: total + comp })
}

// ---- 待实现 ----

// 位下标求和掩码：第 j 个掩码只保留“下标二进制第 j 位为 1”的位。
// 于是 Σ(置位下标) = Σ_j 2^j * popcount(word & MASK[j])，无查表、无分配。
const M0: u64 = 0xAAAA_AAAA_AAAA_AAAA;
const M1: u64 = 0xCCCC_CCCC_CCCC_CCCC;
const M2: u64 = 0xF0F0_F0F0_F0F0_F0F0;
const M3: u64 = 0xFF00_FF00_FF00_FF00;
const M4: u64 = 0xFFFF_0000_FFFF_0000;
const M5: u64 = 0xFFFF_FFFF_0000_0000;

#[inline(always)]
fn index_sum(word: u64) -> u64 {
    let c0 = (word & M0).count_ones() as u64;
    let c1 = (word & M1).count_ones() as u64;
    let c2 = (word & M2).count_ones() as u64;
    let c3 = (word & M3).count_ones() as u64;
    let c4 = (word & M4).count_ones() as u64;
    let c5 = (word & M5).count_ones() as u64;
    c0 + 2 * c1 + 4 * c2 + 8 * c3 + 16 * c4 + 32 * c5
}

#[inline(always)]
fn neumaier(acc: &mut f64, comp: &mut f64, x: f64) {
    let t = *acc + x;
    if acc.abs() >= x.abs() {
        *comp += (*acc - t) + x;
    } else {
        *comp += (x - t) + *acc;
    }
    *acc = t;
}

/// 返回置位数、最小置位下标、最大置位下标与加权总和；错误码见 Code。
/// 空位图的 first/last 均为 -1。
///
/// 全程只读输入切片、只用栈上标量，因此单次调用堆分配 0 次、峰值 0 字节；
/// 无全局可变状态，任意线程并发调用互不影响。
pub fn scan(data: &[u8]) -> Result<Report, Code> {
    let (nbits, bias, step) = header(data)?;
    let nwords = (nbits + 63) / 64;
    let body = &data[24..];

    let mut bits = 0u64;
    let mut first: i64 = -1;
    let mut last: i64 = -1;
    let mut ksum = 0u64;

    let tail = nbits % 64;
    let tail_mask = if tail == 0 { u64::MAX } else { (1u64 << tail) - 1 };

    for (wi, chunk) in body.chunks_exact(8).enumerate() {
        let mut word = u64::from_le_bytes(chunk.try_into().unwrap());
        // 超出声明位数的尾字高位一律忽略。
        if wi + 1 == nwords {
            word &= tail_mask;
        }
        if word == 0 {
            continue;
        }
        let base = (wi * 64) as u64;
        let nw = word.count_ones() as u64;
        bits += nw;
        if first < 0 {
            first = (base + word.trailing_zeros() as u64) as i64;
        }
        last = (base + 63 - word.leading_zeros() as u64) as i64;
        // 字内下标和 + 字基址 × 本字置位数
        ksum += index_sum(word) + base * nw;
    }

    // 总和 = Σ(bias + k*step) = bits*bias + ksum*step；两项先各自舍入，
    // 再用 Neumaier 补偿求和，避免大偏置下低位被吞掉。
    let mut acc = 0.0f64;
    let mut comp = 0.0f64;
    neumaier(&mut acc, &mut comp, bias * bits as f64);
    neumaier(&mut acc, &mut comp, step * ksum as f64);
    let total = acc + comp;

    Ok(Report { bits, first, last, total })
}
