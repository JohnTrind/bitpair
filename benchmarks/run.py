#!/usr/bin/env python3
"""Reproducible benchmark: BitPair vs gzip -9 and zstd -19.

The inputs are generated with a fixed seed, so the sizes are the same on every
machine (the 'code' input is the standard library and depends on your Python).
Usage: python benchmarks/run.py   (pip install zstandard for the zstd column)
"""
import csv
import gzip
import io
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bitpair

NAMES = "ana joao maria rui sofia pedro ines tiago marta luis".split()
CITIES = ["Lisboa", "Porto", "Coimbra", "Braga", "Faro", "Aveiro"]


def make_json(rng):
    return json.dumps([
        {"id": i, "name": rng.choice(NAMES), "city": rng.choice(CITIES),
         "active": rng.random() < 0.7, "score": round(rng.random() * 100, 2),
         "tags": rng.sample(["new", "vip", "beta", "trial"], 2)}
        for i in range(2500)], indent=1).encode()


def make_logs(rng):
    lines = []
    for i in range(3500):
        level = rng.choices(["INFO", "WARN", "ERROR"], [8, 2, 1])[0]
        lines.append(f"2026-01-01T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d} {level} "
                     f"[worker-{rng.randint(1, 8)}] request id={rng.getrandbits(32):08x} "
                     f"path=/api/v1/{rng.choice(NAMES)} took {rng.randint(1, 900)}ms")
    return "\n".join(lines).encode()


def make_csv(rng):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "name", "city", "amount", "quantity"])
    for i in range(7000):
        w.writerow([i, rng.choice(NAMES), rng.choice(CITIES),
                    round(rng.random() * 1000, 2), rng.randint(1, 50)])
    return buf.getvalue().encode()


def make_code(_):
    files = ["argparse.py", "ast.py", "json/decoder.py", "json/encoder.py", "shutil.py"]
    return b"".join((Path(json.__file__).parent.parent / f).read_bytes() for f in files)


def main():
    try:
        import zstandard
        zstd = zstandard.ZstdCompressor(level=19).compress
    except ImportError:
        zstd = None
    print(f"{'input':<6} {'size':>9} {'BitPair':>9} {'gzip -9':>9} {'zstd -19':>9} {'time':>7}  round-trip")
    for name, make in [("json", make_json), ("logs", make_logs),
                       ("csv", make_csv), ("code", make_code)]:
        data = make(random.Random(42))
        t0 = time.time()
        enc = bitpair.encode(data, name)
        secs = time.time() - t0
        ok = bitpair.decode(enc)[0] == data
        pct = lambda n: f"{n / len(data) * 100:.1f}%"
        print(f"{name:<6} {len(data):>9,} {pct(len(enc)):>9} "
              f"{pct(len(gzip.compress(data, 9))):>9} "
              f"{pct(len(zstd(data))) if zstd else '-':>9} {secs:>6.1f}s  {'ok' if ok else 'FAILED'}")


if __name__ == "__main__":
    main()
