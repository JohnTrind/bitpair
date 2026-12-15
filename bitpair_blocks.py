#!/usr/bin/env python3
"""
BitPair blocks: splits the input into independent blocks, each with its own
dictionary. Blocks are encoded and decoded in parallel, and a single block can
be decompressed without touching the rest (random access).

File format:
  [magic: 4B "BP09"]
  [ext_len: 1B][ext: N bytes]
  [block_size: 4B]         <- original size of each block
  [n_blocks: 4B]
  [block_offset_0: 8B]     <- absolute offset of each compressed block
  [block_offset_1: 8B]
  ...
  [block_data_0]
  [block_data_1]
  ...
"""

import os, sys, struct, time, gzip
from multiprocessing import Pool, cpu_count

import bitpair   # per-block encode/decode

MAGIC      = b'BP09'
BLOCK_SIZE = 256 * 1024  # 256 KB per block

# ---------------------------------------------------------------------------
# Worker functions (must be top-level for multiprocessing)
# ---------------------------------------------------------------------------
def _encode_block(args):
    idx, block_data, ext, max_rounds = args
    return idx, bitpair.encode(block_data, ext, max_rounds=max_rounds)

def _decode_block(args):
    idx, block_bytes = args
    data, _ = bitpair.decode(block_bytes)
    return idx, data

# ---------------------------------------------------------------------------
# Encode
# ---------------------------------------------------------------------------
def encode(data: bytes, ext: str,
           block_size: int = BLOCK_SIZE,
           max_rounds: int = 15,
           workers: int = None,
           verbose: bool = False) -> bytes:

    if workers is None:
        workers = min(cpu_count(), 8)

    blocks = [data[i:i+block_size] for i in range(0, len(data), block_size)]
    n_blocks = len(blocks)

    if verbose:
        print(f"Input    : {len(data)/1e6:.2f} MB")
        print(f"Blocks   : {n_blocks} × {block_size//1024}KB")
        print(f"Workers  : {workers}")

    t0 = time.time()
    tasks = [(i, b, ext, max_rounds) for i, b in enumerate(blocks)]

    if workers == 1 or n_blocks == 1:
        results = [_encode_block(t) for t in tasks]
    else:
        with Pool(processes=workers) as pool:
            results = pool.map(_encode_block, tasks)

    results.sort(key=lambda x: x[0])
    encoded_blocks = [r[1] for r in results]
    elapsed = time.time() - t0

    if verbose:
        total_enc = sum(len(b) for b in encoded_blocks)
        print(f"Encoded  : {total_enc/1e6:.2f} MB ({total_enc/len(data)*100:.1f}%) in {elapsed:.1f}s")
        print(f"Throughput: {len(data)/1e6/elapsed:.2f} MB/s")

    # assemble the file
    ext_b = ext.encode('utf-8')
    header = MAGIC
    header += struct.pack('B', len(ext_b)) + ext_b
    header += struct.pack('>II', block_size, n_blocks)

    # offsets: fixed header + n_blocks * 8 (offset table)
    header_size = len(header) + n_blocks * 8
    offsets = []
    cur = header_size
    for eb in encoded_blocks:
        offsets.append(cur)
        cur += len(eb)

    offset_table = b''.join(struct.pack('>Q', o) for o in offsets)
    return header + offset_table + b''.join(encoded_blocks)

# ---------------------------------------------------------------------------
# Decode (full)
# ---------------------------------------------------------------------------
def decode(data: bytes, workers: int = None) -> tuple[bytes, str]:
    if workers is None:
        workers = min(cpu_count(), 8)

    pos = 0
    assert data[pos:pos+4] == MAGIC, "Not a BP09 file"
    pos += 4

    ext_len = data[pos]; pos += 1
    ext = data[pos:pos+ext_len].decode('utf-8'); pos += ext_len

    block_size, n_blocks = struct.unpack('>II', data[pos:pos+8]); pos += 8

    offsets = [struct.unpack('>Q', data[pos+i*8:pos+i*8+8])[0] for i in range(n_blocks)]
    pos += n_blocks * 8

    # split into blocks
    block_bytes_list = []
    for i, off in enumerate(offsets):
        end = offsets[i+1] if i+1 < n_blocks else len(data)
        block_bytes_list.append((i, data[off:end]))

    tasks = block_bytes_list
    if workers == 1 or n_blocks == 1:
        results = [_decode_block(t) for t in tasks]
    else:
        with Pool(processes=workers) as pool:
            results = pool.map(_decode_block, tasks)

    results.sort(key=lambda x: x[0])
    return b''.join(r[1] for r in results), ext

# ---------------------------------------------------------------------------
# Decode a single block (random access)
# ---------------------------------------------------------------------------
def decode_block(data: bytes, block_idx: int) -> bytes:
    pos = 0
    assert data[pos:pos+4] == MAGIC
    pos += 4
    ext_len = data[pos]; pos += 1
    ext = data[pos:pos+ext_len].decode('utf-8'); pos += ext_len
    block_size, n_blocks = struct.unpack('>II', data[pos:pos+8]); pos += 8

    assert 0 <= block_idx < n_blocks, f"Block {block_idx} out of range (0..{n_blocks-1})"
    offsets = [struct.unpack('>Q', data[pos+i*8:pos+i*8+8])[0] for i in range(n_blocks)]

    off = offsets[block_idx]
    end = offsets[block_idx+1] if block_idx+1 < n_blocks else len(data)
    block_data, _ = bitpair.decode(data[off:end])
    return block_data

# ---------------------------------------------------------------------------
# Info about a compressed file
# ---------------------------------------------------------------------------
def info(data: bytes):
    pos = 0
    assert data[pos:pos+4] == MAGIC
    pos += 4
    ext_len = data[pos]; pos += 1
    ext = data[pos:pos+ext_len].decode(); pos += ext_len
    block_size, n_blocks = struct.unpack('>II', data[pos:pos+8]); pos += 8
    offsets = [struct.unpack('>Q', data[pos+i*8:pos+i*8+8])[0] for i in range(n_blocks)]

    print(f"Format   : BP09")
    print(f"Extension: .{ext}")
    print(f"Blocks   : {n_blocks} × {block_size//1024}KB")
    print(f"Total    : {len(data)/1e6:.2f} MB compressed")
    print()
    print(f"{'Block':>6} {'Offset':>12} {'Size':>10}")
    print('-' * 32)
    for i, off in enumerate(offsets):
        end = offsets[i+1] if i+1 < n_blocks else len(data)
        print(f"{i:>6} {off:>12,} {end-off:>10,}")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    import argparse
    p = argparse.ArgumentParser(description='BitPair with parallel blocks')
    sub = p.add_subparsers(dest='cmd')

    enc = sub.add_parser('encode', help='compress file')
    enc.add_argument('input')
    enc.add_argument('-o','--out')
    enc.add_argument('--block-size', type=int, default=256,
                     help='block size in KB (default 256)')
    enc.add_argument('--rounds', type=int, default=15)
    enc.add_argument('--workers', type=int, default=None)
    enc.add_argument('--verbose', action='store_true')

    dec = sub.add_parser('decode', help='decompress file')
    dec.add_argument('input')
    dec.add_argument('-o','--out')
    dec.add_argument('--workers', type=int, default=None)
    dec.add_argument('--block', type=int, default=None,
                     help='decode only block N (random access)')

    nfo = sub.add_parser('info', help='show file info')
    nfo.add_argument('input')

    bench = sub.add_parser('bench', help='encode+decode+verify+compare')
    bench.add_argument('input')
    bench.add_argument('--block-size', type=int, default=256)
    bench.add_argument('--rounds', type=int, default=15)
    bench.add_argument('--workers', type=int, default=None)
    bench.add_argument('--verbose', action='store_true')

    args = p.parse_args()
    if not args.cmd: p.print_help(); return

    if args.cmd == 'encode':
        ext = os.path.splitext(args.input)[1].lstrip('.') or 'bin'
        with open(args.input,'rb') as f: data = f.read()
        t0 = time.time()
        result = encode(data, ext,
                        block_size=args.block_size*1024,
                        max_rounds=args.rounds,
                        workers=args.workers,
                        verbose=args.verbose)
        elapsed = time.time() - t0
        out_path = args.out or args.input + '.bp9'
        with open(out_path,'wb') as f: f.write(result)
        print(f"{len(data)/1e6:.2f} MB → {len(result)/1e6:.2f} MB "
              f"({len(result)/len(data)*100:.1f}%) in {elapsed:.1f}s → {out_path}")

    elif args.cmd == 'decode':
        with open(args.input,'rb') as f: data = f.read()
        t0 = time.time()
        if args.block is not None:
            result = decode_block(data, args.block)
            print(f"Block {args.block}: {len(result):,} bytes decoded in {time.time()-t0:.2f}s")
            if args.out:
                with open(args.out,'wb') as f: f.write(result)
        else:
            result, ext = decode(data, workers=args.workers)
            elapsed = time.time() - t0
            out_path = args.out or args.input.replace('.bp9','') + '_dec.' + ext
            with open(out_path,'wb') as f: f.write(result)
            print(f"{len(data)/1e6:.2f} MB → {len(result)/1e6:.2f} MB in {elapsed:.1f}s → {out_path}")

    elif args.cmd == 'info':
        with open(args.input,'rb') as f: data = f.read()
        info(data)

    elif args.cmd == 'bench':
        ext = os.path.splitext(args.input)[1].lstrip('.') or 'bin'
        with open(args.input,'rb') as f: original = f.read()
        orig = len(original)
        workers = args.workers or min(cpu_count(), 8)
        n_blocks = (orig + args.block_size*1024 - 1) // (args.block_size*1024)

        t0 = time.time()
        encoded = encode(original, ext,
                         block_size=args.block_size*1024,
                         max_rounds=args.rounds,
                         workers=args.workers,
                         verbose=args.verbose)
        t_enc = time.time() - t0

        t0 = time.time()
        decoded, _ = decode(encoded, workers=args.workers)
        t_dec = time.time() - t0

        ok = "✓" if decoded == original else "✗ MISMATCH"
        gz = gzip.compress(original, compresslevel=9)

        try:
            import zstandard as zstd
            zs = len(zstd.ZstdCompressor(level=19).compress(original))
            zstd_str = f"  zstd-19  : {zs:>9,}  ({zs/orig*100:.1f}%)"
        except ImportError:
            zstd_str = ""

        print(f"\n{'='*55}")
        print(f"File      : {args.input}  ({orig/1e6:.2f} MB)")
        print(f"Blocks    : {n_blocks} × {args.block_size}KB  workers={workers}")
        print(f"BitPair   : {len(encoded):>9,}  ({len(encoded)/orig*100:.1f}%)  "
              f"enc={t_enc:.1f}s  dec={t_dec:.1f}s")
        print(f"gzip -9   : {len(gz):>9,}  ({len(gz)/orig*100:.1f}%)")
        if zstd_str: print(zstd_str)
        print(f"Round-trip: {ok}")
        print(f"Throughput: {orig/1e6/t_enc:.2f} MB/s encode  "
              f"{orig/1e6/t_dec:.2f} MB/s decode")

if __name__ == '__main__':
    main()
