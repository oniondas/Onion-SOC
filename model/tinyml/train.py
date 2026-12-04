"""
Train the float MNIST CNN that the tiny-ML demo quantises and runs on OnionSoC.

    python3 model/tinyml/train.py            -> model/tinyml/weights_float.npz

Network (valid 3x3 convolutions, no padding, so no border handling on the chip):

    28x28x1 --conv3x3,8--> 26x26x8 --ReLU, maxpool2--> 13x13x8
            --conv3x3,16-> 11x11x16 --ReLU, maxpool2--> 5x5x16 (floor)
            --FC 400->10--> logits

5,258 parameters (5.2 KB as int8 + int32 biases) and 192,056 multiply-accumulates
per image. Why this size: OnionSoC has 64 KB of SRAM for code, data, stack and
the test images together, and the point is a network with real convolutions
(the kind of kernel CMSIS-NN is built for), not a single dense layer.

The input is the raw pixel / 255, exactly the value the chip feeds as uint8.
Random +-2 pixel shifts during training make the net less sensitive to centring.
"""
import os
import sys

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mnist  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.conv1 = nn.Conv2d(1, 8, 3)
        self.conv2 = nn.Conv2d(8, 16, 3)
        self.fc = nn.Linear(16 * 5 * 5, 10)

    def forward(self, x):
        x = F.max_pool2d(F.relu(self.conv1(x)), 2)
        x = F.max_pool2d(F.relu(self.conv2(x)), 2)
        # flatten in HWC order: that is the order the chip keeps activations in
        x = x.permute(0, 2, 3, 1).reshape(x.shape[0], -1)
        return self.fc(x)


def to_input(img_u8):
    return torch.from_numpy(img_u8.astype(np.float32) / 255.0).unsqueeze(1)


def shift(x, max_s=2):
    """Random integer translation by up to max_s pixels, zero fill."""
    n = x.shape[0]
    dx = torch.randint(-max_s, max_s + 1, (n,))
    dy = torch.randint(-max_s, max_s + 1, (n,))
    p = F.pad(x, (max_s,) * 4)
    out = torch.empty_like(x)
    for i in range(n):
        out[i] = p[i, :, max_s + dy[i]:max_s + dy[i] + 28, max_s + dx[i]:max_s + dx[i] + 28]
    return out


def main(epochs=12, seed=1):
    torch.manual_seed(seed)
    np.random.seed(seed)
    tx, ty, vx, vy = mnist.load()
    x, y = to_input(tx), torch.from_numpy(ty.astype(np.int64))
    xt, yt = to_input(vx), torch.from_numpy(vy.astype(np.int64))
    net = Net()
    opt = torch.optim.Adam(net.parameters(), lr=3e-3)
    steps = epochs * (len(x) // 128)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 3e-3, total_steps=steps)
    for ep in range(epochs):
        net.train()
        perm = torch.randperm(len(x))
        for i in range(0, len(x) - 127, 128):
            idx = perm[i:i + 128]
            loss = F.cross_entropy(net(shift(x[idx])), y[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
        net.eval()
        with torch.no_grad():
            acc = (net(xt).argmax(1) == yt).float().mean().item()
        print(f"epoch {ep + 1:2d}: loss {loss.item():.4f}, float test accuracy {acc * 100:.2f}%")
    sd = {k: v.detach().numpy() for k, v in net.state_dict().items()}
    np.savez(os.path.join(HERE, "weights_float.npz"), **sd)
    print("params:", sum(v.size for v in sd.values()))


if __name__ == "__main__":
    main()
