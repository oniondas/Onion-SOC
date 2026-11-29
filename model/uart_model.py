"""UART 8N1 line model: encode bytes to a per-clock bit stream and decode it back."""


def encode(byte, clocks_per_bit):
    bits = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    out = []
    for b in bits:
        out += [b] * clocks_per_bit
    return out


def baud_error(f_clk, baud):
    div = round(f_clk / baud) - 1
    actual = f_clk / (div + 1)
    return div, (actual - baud) / baud
