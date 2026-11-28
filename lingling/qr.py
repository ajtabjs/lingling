"""A small QR encoder for terminal output (byte mode, level L)."""

LEVEL = 1

# version: (ecc codewords per block, ((blocks, data codewords), ...))
BLOCKS = {
    1: (7, ((1, 19),)),
    2: (10, ((1, 34),)),
    3: (15, ((1, 55),)),
    4: (20, ((1, 80),)),
    5: (26, ((1, 108),)),
    6: (18, ((2, 68),)),
    7: (20, ((2, 78),)),
    8: (24, ((2, 97),)),
    9: (30, ((2, 116),)),
    10: (18, ((2, 68), (2, 69))),
}

ALIGN = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
}

QUIET = 4
PADS = (0xEC, 0x11)
DARK_FG = "\x1b[30m"
LIGHT_FG = "\x1b[97m"
DARK_BG = "\x1b[40m"
LIGHT_BG = "\x1b[107m"
RESET = "\x1b[0m"

EXP = [0] * 512
LOG = [0] * 256
_value = 1
for _index in range(255):
    EXP[_index] = _value
    LOG[_value] = _index
    _value <<= 1
    if _value & 0x100:
        _value ^= 0x11D
for _index in range(255, 512):
    EXP[_index] = EXP[_index - 255]


def _mul(a, b):
    if not a or not b:
        return 0
    return EXP[LOG[a] + LOG[b]]


def _generator(degree):
    poly = [1]

    for i in range(degree):
        out = [0] * (len(poly) + 1)

        for a, x in enumerate(poly):
            if not x:
                continue

            out[a] ^= x
            out[a + 1] ^= _mul(x, EXP[i])

        poly = out

    return poly


def _ecc(data, degree):
    gen = _generator(degree)
    out = list(data) + [0] * degree

    for i in range(len(data)):
        factor = out[i]

        if not factor:
            continue

        for j, g in enumerate(gen):
            out[i + j] ^= _mul(g, factor)

    return out[len(data):]


def _payload(text, version):
    ec, groups = BLOCKS[version]
    total = sum(blocks * size for blocks, size in groups)
    capacity = total * 8
    bits = []

    def put(value, width):
        for i in range(width - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)
    put(len(text), 8 if version < 10 else 16)

    for byte in text:
        put(byte, 8)

    if len(bits) > capacity:
        return None

    bits.extend([0] * min(4, capacity - len(bits)))

    while len(bits) % 8:
        bits.append(0)

    out = [
        int("".join(str(bit) for bit in bits[i:i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]
    index = 0

    while len(out) < total:
        out.append(PADS[index % 2])
        index += 1

    return out


def _codewords(data, version):
    ec, groups = BLOCKS[version]
    blocks = []
    pos = 0

    for count, size in groups:
        for _ in range(count):
            blocks.append(data[pos:pos + size])
            pos += size

    ecc = [_ecc(block, ec) for block in blocks]
    out = []
    longest = max(len(block) for block in blocks)

    for i in range(longest):
        for block in blocks:
            if i < len(block):
                out.append(block[i])

    for i in range(ec):
        for block in ecc:
            out.append(block[i])

    return out


def _format_bits(data):
    value = data << 10
    rest = value

    while rest.bit_length() > 10:
        rest ^= 0x537 << (rest.bit_length() - 11)

    return (value | rest) ^ 0x5412


def _version_bits(version):
    value = version << 12
    rest = value

    while rest.bit_length() > 12:
        rest ^= 0x1F25 << (rest.bit_length() - 13)

    return value | rest


def _mask(mask, row, col):
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0

    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _shape(version, codewords):
    size = version * 4 + 17
    grid = [[0] * size for _ in range(size)]
    fixed = [[False] * size for _ in range(size)]

    def set_(row, col, value):
        grid[row][col] = value
        fixed[row][col] = True

    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                row = top + r
                col = left + c

                if not (0 <= row < size and 0 <= col < size):
                    continue

                inside = 0 <= r <= 6 and 0 <= c <= 6
                edge = r in (0, 6) or c in (0, 6)
                core = 2 <= r <= 4 and 2 <= c <= 4
                set_(row, col, 1 if inside and (edge or core) else 0)

    for i in range(8, size - 8):
        value = 1 if i % 2 == 0 else 0
        set_(6, i, value)
        set_(i, 6, value)

    centers = ALIGN[version]
    last = size - 7

    for row in centers:
        for col in centers:
            if (row, col) in ((6, 6), (6, last), (last, 6)):
                continue

            for r in range(-2, 3):
                for c in range(-2, 3):
                    ring = max(abs(r), abs(c))
                    set_(row + r, col + c, 1 if ring != 1 else 0)

    for i in range(9):
        set_(8, i, 0) if not fixed[8][i] else None
        set_(i, 8, 0) if not fixed[i][8] else None

    for i in range(size - 8, size):
        set_(8, i, 0) if not fixed[8][i] else None
        set_(i, 8, 0) if not fixed[i][8] else None

    if version >= 7:
        bits = _version_bits(version)

        for i in range(18):
            value = (bits >> i) & 1
            set_(i // 3, size - 11 + i % 3, value)
            set_(size - 11 + i % 3, i // 3, value)

    bits = []

    for byte in codewords:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)

    index = 0
    upward = True
    col = size - 1

    while col > 0:
        if col == 6:
            col -= 1

        rows = range(size - 1, -1, -1) if upward else range(size)

        for row in rows:
            for step in (0, 1):
                cell = col - step

                if fixed[row][cell]:
                    continue

                grid[row][cell] = bits[index] if index < len(bits) else 0
                index += 1

        upward = not upward
        col -= 2

    return grid, fixed, size


def _paint(grid, fixed, size, mask):
    out = [row[:] for row in grid]

    for row in range(size):
        for col in range(size):
            if not fixed[row][col] and _mask(mask, row, col):
                out[row][col] ^= 1

    bits = _format_bits((LEVEL << 3) | mask)

    for i in range(15):
        value = (bits >> i) & 1
        row = i if i < 6 else (i + 1 if i < 8 else size - 15 + i)
        out[row][8] = value

        if i < 8:
            out[8][size - 1 - i] = value
        elif i < 9:
            out[8][7] = value
        else:
            out[8][15 - i - 1] = value

    out[size - 8][8] = 1

    return out


def _penalty(grid):
    size = len(grid)
    score = 0

    for line in grid + [list(col) for col in zip(*grid)]:
        run = 1

        for i in range(1, size):
            if line[i] == line[i - 1]:
                run += 1
                continue

            if run >= 5:
                score += 3 + run - 5

            run = 1

        if run >= 5:
            score += 3 + run - 5

        text = "".join("1" if cell else "0" for cell in line)

        for pattern in ("10111010000", "00001011101"):
            start = text.find(pattern)

            while start >= 0:
                score += 40
                start = text.find(pattern, start + 1)

    for row in range(size - 1):
        for col in range(size - 1):
            cell = grid[row][col]

            if (grid[row][col + 1] == cell and grid[row + 1][col] == cell
                    and grid[row + 1][col + 1] == cell):
                score += 3

    dark = sum(sum(row) for row in grid)
    percent = dark * 100 // (size * size)
    score += 10 * (abs(percent - 50) // 5)

    return score


def matrix(text):
    data = text.encode("utf-8")
    chosen = None
    payload = None

    for version in sorted(BLOCKS):
        payload = _payload(data, version)

        if payload is not None:
            chosen = version
            break

    if chosen is None:
        raise ValueError("text is too long for a QR code")

    grid, fixed, size = _shape(chosen, _codewords(payload, chosen))
    best = None

    for mask in range(8):
        out = _paint(grid, fixed, size, mask)
        score = _penalty(out)

        if best is None or score < best[0]:
            best = (score, out)

    return best[1]


def lines(text, quiet=QUIET):
    grid = matrix(text)
    size = len(grid)
    blank = [0] * (size + quiet * 2)
    rows = [[0] * quiet + row + [0] * quiet for row in grid]
    rows = [blank[:] for _ in range(quiet)] + rows + [blank[:] for _ in range(quiet)]
    out = []

    for i in range(0, len(rows), 2):
        top = rows[i]
        bottom = rows[i + 1] if i + 1 < len(rows) else [0] * len(top)
        line = []
        last = ""

        for a, b in zip(top, bottom):
            code = (DARK_FG if a else LIGHT_FG) + (DARK_BG if b else LIGHT_BG)

            if code != last:
                line.append(code)
                last = code

            line.append("\u2580")

        line.append(RESET)
        out.append("".join(line))

    return out


def show(text, quiet=QUIET):
    for line in lines(text, quiet):
        print(line)
