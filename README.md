# BitPair

An experimental file compressor written from scratch in Python, based on
[Re-Pair](https://en.wikipedia.org/wiki/Re-Pair). Built to learn how
dictionary compression works, not to replace zstd.

## How it works

1. Find the most frequent groups of 2 to 4 neighbouring symbols.
2. Replace each group with a new 16-bit symbol and store the rule in a dictionary.
3. Repeat. New symbols form new frequent groups, so the rules build a hierarchy.
4. Keep the round with the smallest total size, then compress the reduced body
   and the dictionary with zlib.

Decoding expands the rules in reverse order.

Each round tries several group sizes and keeps the one with the best net gain:
bytes saved in the body minus bytes added to the dictionary.

## Usage

No dependencies. Python 3.10 or later.

```bash
python bitpair.py encode data.json -o data.bp
python bitpair.py decode data.bp -o restored.json
python bitpair.py bench data.json          # compare with gzip (and zstd, if installed)

# independent blocks: parallel, with random access
python bitpair_blocks.py encode big.json -o big.bp9
python bitpair_blocks.py info big.bp9
python bitpair_blocks.py decode big.bp9 --block 3 -o block3.bin
```

## Results

Compressed size as a percentage of the original, from `python benchmarks/run.py`.
Smaller is better.

| Input | Size | BitPair | gzip -9 | zstd -19 |
|---|---|---|---|---|
| JSON | 328 KB | **6.7%** | 7.4% | 6.2% |
| Logs | 299 KB | 16.1% | 15.5% | 13.3% |
| CSV | 184 KB | 34.4% | 32.2% | 29.6% |
| Python code | 242 KB | 24.1% | 22.8% | 20.7% |

It beats gzip on very repetitive structured data and loses slightly elsewhere.
zstd wins every time. Encoding is slow, roughly 0.02 to 0.1 MB/s, because it is
pure Python.

## What I learned

- **Bytes beat bits.** The first versions worked on a string of 0s and 1s and
  often made files larger. Moving to bytes was the largest single improvement.
- **Know when to stop.** The dictionary grows with every round, and at some
  point it costs more than it saves.
- **Fast paths need tests.** Replacing on the raw buffer was much faster than
  looping over symbols, but a plain `bytes.replace()` can match across the
  boundary between two 16-bit symbols. Text was fine; binary files with many
  zeros were silently corrupted. `replace_aligned()` fixes it and the test suite
  covers it.

## Project layout

| Path | What it is |
|---|---|
| `bitpair.py` | The compressor and its command line |
| `bitpair_blocks.py` | Block container: parallel encode/decode, random access |
| `experiments/` | Two variants that favour recently created symbols (encode only), and an animation of the algorithm |
| `benchmarks/run.py` | Reproducible benchmark with generated inputs |
| `tests/` | Round-trip and fuzz tests: `pip install pytest && pytest` |

## File format

```
[ext_len: 1B][ext][dict_len: 4B][dict, zlib][body_len: 4B][body, zlib]
```

The dictionary is a list of rules, `[n: 2B][n symbols: n x 2B][new symbol: 2B]`,
with `FFFF FFFF` between rounds. Body symbols use the byte order of the machine
that wrote the file (little-endian on x86 and ARM). There is no checksum, so do
not use it for data you cannot afford to lose.

## License

[MIT](LICENSE)
