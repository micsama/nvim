from train_native import *

d, _, _, meta = data()
f = root / "models/live"
p = np.load(f / "native.npz")
with (f / "weights.bin").open("wb") as out:
    for k in ["L", "K", "Wl", "Wk", "B", "E", "cand", "prior"]:
        p[k].astype("<f4").tofile(out)
d = d[2]
d[:, 17:20] = 0
with (f / "verify.bin").open("wb") as out:
    for x in np.array_split(d, 100):
        score = forward(p, p["cand"], p["prior"], x, "context")
        np.column_stack([x[:, :8], x[:, 16], score.argmax(1)]).astype("<i4").tofile(out)
