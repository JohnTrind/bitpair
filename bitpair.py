#!/usr/bin/env python3
"""
BitPair: an experimental Re-Pair style compressor working on bytes.

Each round replaces the most frequent n-grams with new 16-bit symbols and
stores the rules in a dictionary. The reduced body and the dictionary are then
entropy coded with zlib.
"""

import os, sys, zlib, struct, array, time
from collections import Counter

# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------
def seq_to_u16(seq):
    a = array.array('H', seq)
    return a.tobytes()

def u16_to_seq(data):
    a = array.array('H')
    a.frombytes(data)
    return list(a)

def serialize_dict(all_rules):
    out = bytearray()
    for rnd_rules in all_rules:
        for ngram, sym in rnd_rules.items():
            n = len(ngram)
            out += struct.pack(f'>H{n}HH', n, *ngram, sym)
        out += struct.pack('>HH', 0xFFFF, 0xFFFF)
    return bytes(out)

def deserialize_dict(data):
    all_rules, current = [], {}
    i = 0
    while i < len(data):
        n = struct.unpack('>H', data[i:i+2])[0]; i += 2
        if n == 0xFFFF:
            i += 2
            if current: all_rules.append(current); current = {}
            continue
        vals = struct.unpack(f'>{n}H', data[i:i+n*2]); i += n*2
        sym  = struct.unpack('>H', data[i:i+2])[0]; i += 2
        current[vals] = sym
    if current: all_rules.append(current)
    return all_rules

# ---------------------------------------------------------------------------
# Fast replacement via bytes
# ---------------------------------------------------------------------------
def replace_aligned(data, old, new):
    """bytes.replace() that only matches on 16-bit symbol boundaries.

    A plain replace() can match across two neighbouring symbols (odd offset),
    which corrupts data with many zero bytes, i.e. most binary files.
    """
    i = data.find(old)
    if i == -1:
        return data
    out, start = [], 0
    while i != -1:
        if i % 2:
            i = data.find(old, i + 1)
            continue
        out.append(data[start:i])
        out.append(new)
        start = i + len(old)
        i = data.find(old, start)
    out.append(data[start:])
    return b''.join(out)

def fast_replace(seq, rules):
    """Apply a round of disjoint rules on the raw 16-bit buffer instead of
    looping over symbols in Python."""
    data = array.array('H', seq).tobytes()
    for ngram, sym in rules.items():
        ng_b  = array.array('H', ngram).tobytes()
        sym_b = array.array('H', [sym]).tobytes()
        data  = replace_aligned(data, ng_b, sym_b)
    result = array.array('H')
    result.frombytes(data)
    return list(result)

# ---------------------------------------------------------------------------
# Pick disjoint rules (n-grams of one round never share a symbol)
# ---------------------------------------------------------------------------
def pick_rules(seq, n, k, next_sym):
    counts = Counter(tuple(seq[i:i+n]) for i in range(len(seq)-n+1))
    candidates = sorted(
        [(c, ng) for ng, c in counts.items() if c >= 2],
        key=lambda x: (-x[0], x[1])
    )
    rules = {}
    used_vals = set()
    sym = next_sym
    for _, ngram in candidates:
        if len(rules) >= k: break
        if any(v in used_vals for v in ngram): continue
        rules[ngram] = sym
        used_vals.update(ngram)
        sym += 1
    return rules, sym

# ---------------------------------------------------------------------------
# Try round: test one n, return (new_seq, rules, new_next_sym, net_gain)
# ---------------------------------------------------------------------------
def try_round(seq, next_sym, n, k, prev_body_c, prev_dict_raw):
    rules, new_next_sym = pick_rules(seq, n, k, next_sym)
    if not rules:
        return seq, {}, next_sym, float('-inf')

    new_seq = fast_replace(seq, rules)

    new_body_c  = len(zlib.compress(seq_to_u16(new_seq), level=6))
    new_dict_raw = prev_dict_raw + serialize_dict([rules])
    new_dict_c  = len(zlib.compress(new_dict_raw, level=6))
    prev_dict_c = len(zlib.compress(prev_dict_raw, level=6)) if prev_dict_raw else 0
    net = (prev_body_c - new_body_c) - (new_dict_c - prev_dict_c)

    return new_seq, rules, new_next_sym, net

def k_for_round(rnd):
    if rnd < 2:    return 4
    elif rnd < 5:  return 12
    elif rnd < 10: return 20
    elif rnd < 15: return 16
    elif rnd < 20: return 8
    else:          return 4

# ---------------------------------------------------------------------------
# Encode
# ---------------------------------------------------------------------------
def encode(data: bytes, ext: str, max_rounds=200, n_max=4, verbose=False) -> bytes:
    seq = list(data)
    next_sym = 256
    all_rules = []
    best_total, best_state = None, None
    no_improve = 0
    dict_raw_so_far = b''

    if verbose:
        prev_body_c = len(zlib.compress(seq_to_u16(seq), level=6))
        print(f"Input: {len(data):,} bytes  body_c={prev_body_c:,}")
        print(f"{'Rnd':>4} {'k':>3} {'n':>3} {'Rules':>6} {'SeqLen':>9} {'Net':>8} {'DictC':>7} {'BodyC':>7} {'Total':>8}")
        print('-' * 62)

    for rnd in range(max_rounds):
        k = k_for_round(rnd)
        prev_body_c = len(zlib.compress(seq_to_u16(seq), level=6))

        best_n_result = None
        best_net = float('-inf')

        for n in range(2, n_max + 1):
            new_seq, rules, new_sym, net = try_round(
                seq, next_sym, n, k, prev_body_c, dict_raw_so_far)
            if rules and net > best_net:
                best_net = net
                best_n_result = (n, new_seq, rules, new_sym)

        if best_n_result is None or best_net <= 0:
            no_improve += 1
            if verbose:
                print(f"{rnd+1:>4} {k:>3} {'—':>3} {'—':>6} {len(seq):>9,} {'no gain':>8}")
            if no_improve >= 6: break
            continue

        no_improve = 0
        chosen_n, seq, rules, next_sym = best_n_result
        all_rules.append(rules)
        dict_raw_so_far = serialize_dict(all_rules)

        dict_comp = zlib.compress(dict_raw_so_far, level=9)
        body_comp = zlib.compress(seq_to_u16(seq), level=9)
        total = len(dict_comp) + len(body_comp)

        if verbose:
            marker = ' ←' if (best_total is None or total < best_total) else ''
            print(f"{rnd+1:>4} {k:>3} {chosen_n:>3} {len(rules):>6} {len(seq):>9,} "
                  f"{best_net:>8.0f} {len(dict_comp):>7,} {len(body_comp):>7,} {total:>8,}{marker}")

        if best_total is None or total < best_total:
            best_total = total
            best_state = (list(seq), [dict(r) for r in all_rules])

    if best_state is None:
        best_state = (seq, all_rules)

    best_seq, best_rules = best_state
    dict_raw  = serialize_dict(best_rules)
    dict_comp = zlib.compress(dict_raw, level=9)
    body_comp = zlib.compress(seq_to_u16(best_seq), level=9)

    if verbose:
        print(f"\nRounds: {len(best_rules)}  dict: {len(dict_raw):,}→{len(dict_comp):,}  "
              f"body: {len(best_seq):,}sym→{len(body_comp):,}  total: {len(dict_comp)+len(body_comp):,}")

    ext_b = ext.encode('utf-8')
    return (struct.pack('B', len(ext_b)) + ext_b +
            struct.pack('>I', len(dict_comp)) + dict_comp +
            struct.pack('>I', len(body_comp)) + body_comp)

# ---------------------------------------------------------------------------
# Decode
# ---------------------------------------------------------------------------
def decode(data: bytes) -> tuple[bytes, str]:
    pos = 0
    ext_len = data[pos]; pos += 1
    ext = data[pos:pos+ext_len].decode('utf-8'); pos += ext_len
    dict_len = struct.unpack('>I', data[pos:pos+4])[0]; pos += 4
    dict_comp = data[pos:pos+dict_len]; pos += dict_len
    body_len = struct.unpack('>I', data[pos:pos+4])[0]; pos += 4
    body_comp = data[pos:pos+body_len]

    all_rules = deserialize_dict(zlib.decompress(dict_comp))
    seq = u16_to_seq(zlib.decompress(body_comp))

    for rules in reversed(all_rules):
        rev = {sym: list(ngram) for ngram, sym in rules.items()}
        new_seq = []
        for val in seq:
            if val in rev: new_seq.extend(rev[val])
            else:          new_seq.append(val)
        seq = new_seq

    if any(v > 255 for v in seq):
        raise ValueError(f"Decode error: unresolved symbols: {[v for v in seq if v>255][:5]}")
    return bytes(seq), ext

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    import argparse, gzip
    p = argparse.ArgumentParser(description='BitPair compressor')
    sub = p.add_subparsers(dest='cmd')

    for name in ['encode', 'bench']:
        sp = sub.add_parser(name)
        sp.add_argument('input')
        if name == 'encode': sp.add_argument('-o','--out')
        sp.add_argument('--nmax', type=int, default=4)
        sp.add_argument('--verbose', action='store_true')

    dec = sub.add_parser('decode')
    dec.add_argument('input')
    dec.add_argument('-o','--out')

    args = p.parse_args()
    if not args.cmd: p.print_help(); return

    if args.cmd == 'encode':
        ext = os.path.splitext(args.input)[1].lstrip('.') or 'bin'
        with open(args.input,'rb') as f: data = f.read()
        t0 = time.time()
        result = encode(data, ext, n_max=args.nmax, verbose=args.verbose)
        elapsed = time.time() - t0
        out_path = args.out or args.input + '.bp'
        with open(out_path,'wb') as f: f.write(result)
        print(f"{len(data):,} → {len(result):,} bytes ({len(result)/len(data)*100:.1f}%) in {elapsed:.2f}s → {out_path}")

    elif args.cmd == 'decode':
        with open(args.input,'rb') as f: data = f.read()
        result, ext = decode(data)
        out_path = args.out or args.input.replace('.bp','') + '_dec.' + ext
        with open(out_path,'wb') as f: f.write(result)
        print(f"{len(data):,} → {len(result):,} bytes → {out_path}")

    elif args.cmd == 'bench':
        ext = os.path.splitext(args.input)[1].lstrip('.') or 'bin'
        with open(args.input,'rb') as f: original = f.read()
        orig = len(original)

        t0 = time.time()
        encoded = encode(original, ext, n_max=args.nmax, verbose=args.verbose)
        elapsed = time.time() - t0

        gz = gzip.compress(original, compresslevel=9)
        dec, _ = decode(encoded)
        ok = "✓" if dec == original else "✗ MISMATCH"

        try:
            import zstandard as zstd
            zs = len(zstd.ZstdCompressor(level=19).compress(original))
            zstd_str = f"  zstd-19 : {zs:>8,}  ({zs/orig*100:.1f}%)"
        except ImportError:
            zstd_str = ""

        print(f"\n{'='*52}")
        print(f"File      : {args.input}  ({orig/1e3:.0f} KB)")
        print(f"BitPair   : {len(encoded):>8,}  ({len(encoded)/orig*100:.1f}%)  {elapsed:.1f}s")
        print(f"gzip -9   : {len(gz):>8,}  ({len(gz)/orig*100:.1f}%)")
        if zstd_str: print(zstd_str)
        print(f"Round-trip: {ok}")

if __name__ == '__main__':
    main()
