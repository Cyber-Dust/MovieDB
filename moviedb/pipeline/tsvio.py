from pathlib import Path


def _enc(v):
    if v is None:
        return r"\N"
    if isinstance(v, float) and v != v:  # NaN
        return r"\N"
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v).replace("\\", "\\\\")


def write_rows(path: Path, columns, rows):
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(columns) + "\n")
        for r in rows:
            f.write("\t".join(_enc(v) for v in r) + "\n")
            n += 1
    return n


def _dec(s):
    if s == r"\N":
        return None
    return s.replace("\\\\", "\\") if "\\" in s else s


def read_rows(path: Path):
    """Yields (columns, row) pairs lazily: first item is the header list, then value lists."""
    with open(path, encoding="utf-8") as f:
        header = f.readline().rstrip("\n").split("\t")
        yield header
        for line in f:
            yield [_dec(x) for x in line.rstrip("\n").split("\t")]
