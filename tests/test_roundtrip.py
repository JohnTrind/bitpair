"""Round-trip tests: decode(encode(x)) must give back x, byte for byte."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bitpair
import bitpair_blocks


def _sparse(n):
    rng = random.Random(1)
    return bytes(rng.choice([0, 0, 0, 65, 66, 7]) for _ in range(n))


CASES = {
    "empty": b"",
    "one_byte": b"a",
    "text": b"the quick fox and the dog are friends. " * 100,
    "utf8": "coração e pão, açúcar. ".encode() * 100,
    "all_bytes": bytes(range(256)) * 8,
    "runs": b"\x00" * 2000 + b"\xff" * 2000,
    # Regression: a byte-level replace() matched across symbol boundaries and
    # corrupted inputs with many zero bytes.
    "zero_heavy": _sparse(5000),
    "random": random.Random(2).randbytes(4000),
}


@pytest.mark.parametrize("name", CASES)
def test_single_stream(name):
    data = CASES[name]
    out, ext = bitpair.decode(bitpair.encode(data, "bin", max_rounds=15))
    assert out == data
    assert ext == "bin"


@pytest.mark.parametrize("name", CASES)
def test_blocks(name):
    data = CASES[name]
    enc = bitpair_blocks.encode(data, "bin", block_size=1024, workers=1)
    out, _ = bitpair_blocks.decode(enc, workers=1)
    assert out == data


def test_random_access_to_one_block():
    data = CASES["text"]
    enc = bitpair_blocks.encode(data, "txt", block_size=1000, workers=1)
    assert bitpair_blocks.decode_block(enc, 2) == data[2000:3000]


def test_fuzz_small_alphabets():
    rng = random.Random(3)
    for _ in range(60):
        alphabet = [rng.randrange(256) for _ in range(rng.randint(1, 6))] + [0, 1]
        data = bytes(rng.choice(alphabet) for _ in range(rng.randint(0, 600)))
        assert bitpair.decode(bitpair.encode(data, "x", max_rounds=10))[0] == data
