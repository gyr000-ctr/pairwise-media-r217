use std::time::Instant;

use q25_bitscan::{baseline, measure, scan};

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

fn main() {
    let bits = 1usize << 24;
    let mut st = 29u64 | 1;
    let d = bitmap(bits, 0.5, 0.25, |_k| xorshift(&mut st) % 1024 == 0);
    let count = {
        let mut n = 0u64;
        for w in d[24..].chunks(8) {
            n += w.iter().map(|b| b.count_ones() as u64).sum::<u64>();
        }
        n
    };

    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();

    let mut tn = f64::INFINITY;
    let mut peak = 0usize;
    let mut allocs = 0u64;
    for _ in 0..3 {
        let t0 = Instant::now();
        let (rep, mem) = measure(|| scan(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
        peak = mem.peak;
        allocs = mem.allocs;
        std::hint::black_box(rep);
    }
    println!(
        "bitscan bytes={} words={} set_bits={} base_ms={:.3} scan_ms={:.3} ns_per_bit={:.2}",
        d.len(),
        (bits + 63) / 64,
        count,
        tb * 1e3,
        tn * 1e3,
        tn * 1e9 / count.max(1) as f64
    );
    println!(
        "bitscan ratio={:.2}x peak_extra={} B allocs={} total_base={:.17e}",
        tb / tn.max(1e-9),
        peak,
        allocs,
        base.total
    );
}
