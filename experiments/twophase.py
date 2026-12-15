#!/usr/bin/env python3
"""
Two-phase Re-Pair, with two passes per round:
  Phase A (local):  replace patterns that involve recently created symbols
  Phase B (global): a normal Re-Pair pass over the rest
Encode only, used to compare sizes against the plain algorithm.
"""
import zlib, struct, array, time, gzip
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bitpair import fast_replace

def seq_to_u16(seq): return array.array('H', seq).tobytes()

def serialize_dict(all_rules):
    out = bytearray()
    for rnd in all_rules:
        for ng, sym in rnd.items():
            n = len(ng); out += struct.pack(f'>H{n}HH', n, *ng, sym)
        out += struct.pack('>HH', 0xFFFF, 0xFFFF)
    return bytes(out)


def pick_disjoint(scored, k, next_sym):
    rules, used, sym = {}, set(), next_sym
    for ng, _ in scored:
        if len(rules) >= k: break
        if any(v in used for v in ng): continue
        rules[tuple(ng)] = sym; used.update(ng); sym += 1
    return rules, sym

def count_local(seq, recent):
    """Bigrams that touch a recently created symbol."""
    c = Counter()
    for i in range(len(seq)-1):
        a, b = seq[i], seq[i+1]
        if a in recent or b in recent:
            c[(a,b)] += 1
    return {bg: n for bg, n in c.items() if n >= 2}

def count_global(seq):
    c = Counter(zip(seq, seq[1:]))
    return {bg: n for bg, n in c.items() if n >= 2}

def encode(data, ext, mode='twophase', k=16, max_rounds=15,
           local_k=None, verbose=False):
    """
    mode: 'classic' | 'twophase'
    local_k: rules reserved for the local phase (default k//2)
    """
    if local_k is None: local_k = max(2, k // 2)

    seq, next_sym = list(data), 256
    all_rules = []
    best_total, best_state = None, None
    no_improve = 0
    recent = set()

    if verbose:
        print(f"\n[{mode}]  input={len(data):,}B  k={k}  local_k={local_k}")
        print(f"{'Rnd':>4} {'A':>3} {'B':>3} {'seqlen':>9} {'total':>8}")
        print('-'*36)

    for rnd in range(max_rounds):
        rules_this_round = {}

        # ── Phase A: local (only once there are recent symbols) ──
        nA = 0
        if mode == 'twophase' and recent:
            local_scores = count_local(seq, recent)
            if local_scores:
                cand = sorted(local_scores.items(), key=lambda x: (-x[1], str(x[0])))
                rA, next_sym = pick_disjoint(cand, local_k, next_sym)
                if rA:
                    seq = fast_replace(seq, rA)
                    rules_this_round.update(rA)
                    nA = len(rA)

        # ── Phase B: global (fills the rest of k) ──
        remaining = k - len(rules_this_round)
        nB = 0
        if remaining > 0:
            gscores = count_global(seq)
            # skip bigrams that share symbols with this round
            used_now = set()
            for ng in rules_this_round: used_now.update(ng)
            cand = sorted(
                [(bg, n) for bg, n in gscores.items()
                 if not any(v in used_now for v in bg)],
                key=lambda x: (-x[1], str(x[0]))
            )
            rB, next_sym = pick_disjoint(cand, remaining, next_sym)
            if rB:
                seq = fast_replace(seq, rB)
                rules_this_round.update(rB)
                nB = len(rB)

        if not rules_this_round:
            no_improve += 1
            if no_improve >= 5: break
            continue

        no_improve = 0
        recent = set(rules_this_round.values())
        all_rules.append(rules_this_round)

        dict_comp = zlib.compress(serialize_dict(all_rules), level=9)
        body_comp = zlib.compress(seq_to_u16(seq), level=9)
        total = len(dict_comp) + len(body_comp)

        if verbose:
            marker = ' ←' if (best_total is None or total < best_total) else ''
            print(f"{rnd+1:>4} {nA:>3} {nB:>3} {len(seq):>9,} {total:>8,}{marker}")

        if best_total is None or total < best_total:
            best_total = total
            best_state = (list(seq), [dict(r) for r in all_rules])

    if not best_state: best_state = (seq, all_rules)
    bs, br = best_state
    dc = zlib.compress(serialize_dict(br), level=9)
    bc = zlib.compress(seq_to_u16(bs), level=9)
    eb = ext.encode()
    return struct.pack('B',len(eb))+eb+struct.pack('>I',len(dc))+dc+struct.pack('>I',len(bc))+bc

def benchmark(fpath, k=16, max_rounds=15):
    ext = fpath.rsplit('.',1)[-1] if '.' in fpath else 'bin'
    with open(fpath,'rb') as f: data = f.read()
    orig = len(data)
    gz = len(gzip.compress(data, compresslevel=9))

    print(f"\n{'='*58}")
    print(f"File    : {fpath}  ({orig:,} bytes)")
    print(f"gzip -9 : {gz:,}  ({gz/orig*100:.1f}%)")
    print()
    print(f"{'Mode':<28} {'bytes':>9} {'ratio':>7} {'time':>7}")
    print('-'*54)

    t0=time.time(); ec=encode(data,ext,mode='classic',k=k,max_rounds=max_rounds); tc=time.time()-t0
    print(f"{'classic':<28} {len(ec):>9,} {len(ec)/orig*100:>6.1f}% {tc:>6.1f}s")

    for lk in [k//4, k//2, k*3//4]:
        t0=time.time(); e=encode(data,ext,mode='twophase',k=k,max_rounds=max_rounds,local_k=lk); t=time.time()-t0
        d = len(e)-len(ec)
        m = f'  ↓{-d}B better' if d<0 else (f'  ↑{d}B worse' if d>0 else '  = same')
        print(f"{'twophase local_k='+str(lk):<28} {len(e):>9,} {len(e)/orig*100:>6.1f}% {t:>6.1f}s{m}")

if __name__ == '__main__':
    import sys
    files = sys.argv[1:] or sys.exit('usage: python ' + sys.argv[0] + ' FILE...')
    for f in files:
        try: benchmark(f)
        except FileNotFoundError: print(f"not found: {f}")
