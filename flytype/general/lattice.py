"""Frozen encoder + trainable low-rank linear-chain CRF on syllable lattices."""
import json
import numpy as np
from general.eval import Predictor, ROOT

K = 8
RANK = 32


def decode(scores, factors, states=None):
    # Viterbi over character choices, including characters outside sentence top-k.
    left, right, *gate = factors
    if gate:
        gates = 1 + np.tanh(states[:-1] @ gate[0] + states[1:] @ gate[1])
    back, nodes = [], []
    for chars, logits, offset in scores:
        idx = np.argsort(-logits, kind="stable")[:K]
        ids = idx + offset
        value = logits[idx]
        if nodes:
            source = left[prev]
            if gate:
                source = source * gates[len(back)]
            paths = value_prev[:, None] + source @ right[ids].T
            back.append(paths.argmax(axis=0))
            value = value + paths.max(axis=0)
        nodes.append([chars[j] for j in idx])
        prev, value_prev = ids, value
    j = int(value_prev.argmax())
    result = [nodes[-1][j]]
    for row, path in zip(nodes[-2::-1], reversed(back)):
        j = path[j]
        result.append(row[j])
    return "".join(reversed(result))


def evaluate(model, rows, factors):
    stats = dict(total=0, baseline=0, joint=0, fixed=0, broken=0)
    for keys, target in rows:
        stats["total"] += 1
        raw, states = model.features(keys)
        if not raw:
            continue
        scores = [(c,v,model.code[keys[2*i:2*i+2]][2].start) for i,(c,v) in enumerate(raw)]
        old = "".join(c[v.argmax()] for c,v in raw)==target
        new = decode(scores, factors, states)==target
        stats["baseline"] += old
        stats["joint"] += new
        stats["fixed"] += new and not old
        stats["broken"] += old and not new
    return stats


def train(BASE, OUT, experiment, gated):
    import mlx.core as mx
    import mlx.optimizers as optim
    import general.train as base
    base.D = 256
    mx.random.seed(17)
    rng = np.random.default_rng(17)
    train, dev, allowed, cfg = base.dataset(social=True, cursor=True, expanded=experiment)
    model = Predictor(BASE)
    assert cfg["table"] == model.cfg["table"]
    assert list(base.DILATIONS) == model.cfg["dilation"]
    n = len(model.w["embed.weight"])
    if "transformer" in model.cfg:
        encoder = base.ContextEncoder(n,model.cfg)
    else:
        encoder = base.Encoder(n,cfg["nclasses"])
    encoder.load_weights(str(BASE/"encoder.safetensors"))
    encoder.set_dtype(mx.float32)
    params = {k: mx.random.normal((cfg["nclasses"], RANK))*.03 for k in ("left","right")}
    if gated:
        with np.load(ROOT/"private/lattice-balanced/edges.npz") as weights:
            params = {k: mx.array(weights[k]) for k in ("left","right")}
        for k in ("before","after"):
            params[k] = mx.zeros((base.D,RANK))
    opt = optim.AdamW(learning_rate=.0005 if gated else .008)
    opt.init(params)

    def loss(p, ids, unary, valid, h):
        # Gold is column zero. Subtract its path score from the log partition.
        source = p["left"][ids[:,:-1]]
        if gated:
            gate = 1 + mx.tanh(h[:,:-1] @ p["before"] + h[:,1:] @ p["after"])
            source = source * gate[:,:,None,:]
        edges = source @ p["right"][ids[:,1:]].swapaxes(-1,-2)
        alpha = unary[:,0]
        gold = unary[:,0,0]
        for i in range(1, ids.shape[1]):
            edge = edges[:,i-1]
            update = unary[:,i] + mx.logsumexp(alpha[:,:,None]+edge, axis=1)
            alpha = mx.where(valid[:,i,None], update, alpha)
            gold = gold + mx.where(valid[:,i], unary[:,i,0]+edge[:,0,0], 0.)
        return (mx.logsumexp(alpha, axis=1)-gold).sum()/valid.sum()

    grad = mx.value_and_grad(loss)

    def step(p, state, data):
        opt.state = state
        x, y = data[:,0], data[:,1]
        choices = allowed[x]
        h = encoder.states(x) if "transformer" in model.cfg else encoder.encode(x)
        logits = mx.take_along_axis(encoder.head(h),mx.maximum(choices,0),axis=2)
        scores = mx.where(choices>=0, logits, -1e4)
        order = mx.argsort(mx.where(mx.arange(choices.shape[-1])==y[:,:,None], -1e5, -scores),axis=-1)[:,:,:K]
        ids = mx.take_along_axis(choices, order, axis=2)
        unary = mx.take_along_axis(scores, order, axis=2)
        val,g = grad(p, mx.maximum(ids,0), unary, y>=0, h)
        return opt.apply_gradients(g,p), opt.state, val

    run = mx.compile(step)
    table = list(cfg["table"])
    rows = []
    for x,y in dev:
        keys = [table[i] for i in x if i]
        rows.append(("".join(keys),"".join(cfg["table"][k][j] for k,j in zip(keys,y))))
    OUT.mkdir(exist_ok=True)
    best = -1
    for epoch in range(2):
        rng.shuffle(train)
        lengths = (train[:,0]!=0).sum(1)
        batches = []
        for lo,hi in ((1,8),(8,16),(16,24)):
            group = train[(lengths>lo)&(lengths<=hi),:,:hi]
            batches.extend(group[i:i+128] for i in range(0,len(group),128))
        rng.shuffle(batches)
        for i,b in enumerate(batches):
            params,state,val = run(params,opt.state,mx.array(b))
            opt.state = state
            mx.eval(params,state,val)
            if i%500==0:
                print(epoch+1,i,len(batches),val.item(),flush=True)
        names = ["left","right"] + (["before","after"] if gated else [])
        factors = [np.array(params[k]) for k in names]
        stats = evaluate(model,rows,factors)
        print("dev",stats,flush=True)
        if stats["joint"] > best:
            best = stats["joint"]
            np.savez(OUT/"edges.npz",**dict(zip(names,factors)))
            (OUT/"config.json").write_text(json.dumps(dict(base=BASE.name,k=K,rank=RANK,epoch=epoch+1,dev=stats)))


def test_full(BASE, OUT):
    from general.eval_cursor import records
    model = Predictor(BASE)
    with np.load(OUT/"edges.npz") as weights:
        factors = [weights[k] for k in weights.files]
    rows = list(records())
    stats = evaluate(model, rows, factors)
    for name in ("global-small", "global-large"):
        reference = Predictor(ROOT/"private"/("cursor-"+name))
        stats[name] = sum("".join(c[v.argmax()] for c,v in reference.scores(k)) == t for k,t in rows)
    print("public-full", stats)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--base", choices=["wide","balanced"], default="balanced")
    parser.add_argument("--gated",action="store_true")
    args = parser.parse_args()
    if args.gated and args.base!="balanced":
        parser.error("gated uses the balanced Transformer")
    checkpoint = ROOT/"private"/("cursor-"+args.base)
    output = ROOT/"private"/("lattice" if args.base=="wide" else "lattice-balanced")
    if args.gated:
        output = ROOT/"private/lattice-gated"
    if args.test:
        test_full(checkpoint, output)
    else:
        train(checkpoint, output, args.base, args.gated)
