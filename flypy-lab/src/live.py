from train_native import *

if __name__ == "__main__":
    sets, cand, prior, meta = data()
    for s in sets:
        s[:, 17:20] = 0
    # Keep the standard checkpoint, use a separate name for the online variant.
    import train_native

    train_native.outdir = root / "models/live"
    train_native.outdir.mkdir(exist_ok=True)
    for mode in ["keys", "context"]:
        fit(sets, cand, prior, meta, mode)
    p = np.load(train_native.outdir / "native.npz")
    d = sets[2]
    y = forward(p, cand, prior, d, "context").argmax(1)
    print("correct", int((y == d[:, -1]).sum()), len(d))
    ids = {v: k for k, v in meta["chars"].items()}
    ks = {v: k for k, v in meta["codes"].items()}
    from collections import defaultdict

    gr = defaultdict(dict)
    for row, j in zip(d, y):
        if row[-1] != j:
            continue
        code = ks[row[16]]
        gr[code][ids[cand[row[16], j]]] = "".join(ids.get(i, "") for i in row[:8])
    for code in [
        "ui",
        "de",
        "ji",
        "qi",
        "vi",
        "fu",
        "ke",
        "ys",
        "gu",
        "ma",
        "xx",
        "xi",
        "uo",
        "wu",
        "zu",
        "go",
        "uh",
        "bu",
        "fa",
        "zi",
    ]:
        print(code, gr[code])
