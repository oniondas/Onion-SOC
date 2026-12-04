"""
MNIST loader for the tiny-ML demo (no framework needed).

The four IDX files (LeCun et al., 1998) are fetched once into model/tinyml/data/
(git-ignored). IDX format: big-endian magic, dimension sizes, then raw uint8.
"""
import gzip
import os
import struct
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
MIRROR = "https://storage.googleapis.com/cvdf-datasets/mnist/"
FILES = {
    "train_x": "train-images-idx3-ubyte.gz",
    "train_y": "train-labels-idx1-ubyte.gz",
    "test_x": "t10k-images-idx3-ubyte.gz",
    "test_y": "t10k-labels-idx1-ubyte.gz",
}


def _read_idx(path):
    with gzip.open(path, "rb") as f:
        raw = f.read()
    magic, = struct.unpack(">I", raw[:4])
    ndim = magic & 0xFF
    dims = struct.unpack(">" + "I" * ndim, raw[4:4 + 4 * ndim])
    return np.frombuffer(raw, np.uint8, offset=4 + 4 * ndim).reshape(dims)


def load():
    """Returns (train_x, train_y, test_x, test_y); images uint8 [N, 28, 28]."""
    os.makedirs(DATA, exist_ok=True)
    out = []
    for key in ("train_x", "train_y", "test_x", "test_y"):
        path = os.path.join(DATA, FILES[key])
        if not os.path.exists(path):
            print("fetching", FILES[key])
            urllib.request.urlretrieve(MIRROR + FILES[key], path)
        out.append(_read_idx(path))
    return tuple(out)
