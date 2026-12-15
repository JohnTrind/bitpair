#!/usr/bin/env python3
"""
Local propagation: Re-Pair that boosts pairs involving symbols created in the
previous round. Encode only, used to compare sizes against the plain algorithm.
"""
import zlib, struct, array, time, gzip
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bitpair import fast_replace

def seq_to_u16(seq):
    a = array.array('H', seq); return a.tobytes()

def serialize_dict(all_rules):
    out = bytearray()
    for rnd_rules in all_rules:
        for ngram, sym in rnd_rules.items():
            n = len(ngram)
            out += struct.pack(f'>H{n}HH', n, *ngram, sym)
        out += struct.pack('>HH', 0xFFFF, 0xFFFF)
    return bytes(out)


def pick_disjoint(scored_bigrams, k, next_sym):
    """scored_bigrams: list of (tuple_of_ints, score), sorted descending."""
    rules = {}
    used  = set()
    sym   = next_sym
    for ngram, _ in scored_bigrams:
        if len(rules) >= k: break
        if any(v in used for v in ngram): continue
        rules[tuple(ngram)] = sym
        used.update(ngram)
        sym += 1
    return rules, sym

def get_scores(seq, recent_syms=None, boost=4.0):
    """Count bigrams, optionally boosting recently created symbols."""
    counts = Counter(zip(seq, seq[1:]))
    if not recent_syms:
        return {bg: c for bg, c in counts.items() if c >= 2}

    scores = {}
    for bg, c in counts.items():
        if c < 2: continue
        local = (bg[0] in recent_syms or bg[1] in recent_syms)
        scores[bg] = c * (boost if local else 1.0)
    return scores

def one_round(seq, next_sym, k, recent_syms=None, boost=4.0):
    scores = get_scores(seq, recent_syms, boost)
    if not scores: return seq, {}, next_sym

    candidates = sorted(scores.items(), key=lambda x: (-x[1], str(x[0])))
    rules, new_sym = pick_disjoint(candidates, k, next_sym)
    if not rules: return seq, {}, next_sym
    return fast_replace(seq, rules), rules, new_sym

def encode(data, ext, mode='classic', k=16, max_rounds=15, boost=4.0, verbose=False):
    seq       = list(data)
    next_sym  = 256
    all_rules = []
    best_total, best_state = None, None
    no_improve   = 0
    dict_raw     = b''
    recent_syms  = None

    if verbose:
        print(f"\n[{mode}{'  boost='+str(boost) if mode=='local' else ''}]  "
              f"input={len(data):,}B  k={k}")
        print(f"{'Rnd':>4} {'rules':>6} {'seqlen':>9} {'dict_c':>7} {'body_c':>7} {'total':>8}")
        print('-'*50)

    for rnd in range(max_rounds):
        rs = recent_syms if mode == 'local' else None
        new_seq, rules, next_sym = one_round(seq, next_sym, k, rs, boost)

        if not rules:
            no_improve += 1
            if no_improve >= 5: break
            continue

        no_improve  = 0
        recent_syms = set(rules.values())
        all_rules.append(rules)
        dict_raw    = serialize_dict(all_rules)

        dict_comp = zlib.compress(dict_raw, level=9)
        body_comp = zlib.compress(seq_to_u16(new_seq), level=9)
        total     = len(dict_comp) + len(body_comp)

        if verbose:
            marker = ' ←' if (best_total is None or total < best_total) else ''
            print(f"{rnd+1:>4} {len(rules):>6} {len(new_seq):>9,} "
                  f"{len(dict_comp):>7,} {len(body_comp):>7,} {total:>8,}{marker}")

        if best_total is None or total < best_total:
            best_total = total
            best_state = (list(new_seq), [dict(r) for r in all_rules])

        seq = new_seq

    if not best_state: best_state = (seq, all_rules)
    best_seq, best_rules = best_state
    dc = zlib.compress(serialize_dict(best_rules), level=9)
    bc = zlib.compress(seq_to_u16(best_seq), level=9)
    ext_b = ext.encode()
    return struct.pack('B',len(ext_b))+ext_b+struct.pack('>I',len(dc))+dc+struct.pack('>I',len(bc))+bc

def benchmark(fpath, k=16, max_rounds=15, boosts=[2.0, 4.0, 8.0, 16.0]):
    ext = fpath.rsplit('.',1)[-1] if '.' in fpath else 'bin'
    with open(fpath,'rb') as f: data = f.read()
    orig = len(data)
    gz   = len(gzip.compress(data, compresslevel=9))

    print(f"\n{'='*58}")
    print(f"File    : {fpath}  ({orig:,} bytes)")
    print(f"gzip -9 : {gz:,}  ({gz/orig*100:.1f}%)")
    print()
    print(f"{'Mode':<26} {'bytes':>9} {'ratio':>7} {'time':>7}")
    print('-'*52)

    t0=time.time(); ec=encode(data,ext,mode='classic',k=k,max_rounds=max_rounds); tc=time.time()-t0
    print(f"{'classic (global)':<26} {len(ec):>9,} {len(ec)/orig*100:>6.1f}% {tc:>6.1f}s")

    best_local = None
    for boost in boosts:
        t0=time.time(); el=encode(data,ext,mode='local',k=k,max_rounds=max_rounds,boost=boost); tl=time.time()-t0
        diff = len(el) - len(ec)
        marker = f'  ↓{-diff}B better' if diff < 0 else (f'  ↑{diff}B worse' if diff > 0 else '  = same')
        print(f"{'local boost='+str(boost):<26} {len(el):>9,} {len(el)/orig*100:>6.1f}% {tl:>6.1f}s{marker}")
        if best_local is None or len(el) < best_local:
            best_local = len(el)

    print()
    print(f"Best local vs classic: {best_local-len(ec):+d} bytes "
          f"({'better' if best_local<len(ec) else 'worse'})")

if __name__ == '__main__':
    import sys
    files = sys.argv[1:] or sys.exit('usage: python ' + sys.argv[0] + ' FILE...')
    for f in files:
        try: benchmark(f)
        except FileNotFoundError: print(f"not found: {f}")
