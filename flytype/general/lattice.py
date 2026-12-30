"""Frozen encoder + trainable low-rank linear-chain CRF on syllable lattices."""
import json
import numpy as np
from general.eval import Predictor, ROOT
from general.common_words import bonus

K = 8
RANK = 32
CONTEXT_WEIGHT = .75


def blend_context(model, keys, left, raw, states):
    if not left or not raw:
        return raw, states
    base, h = model.features(keys)
    w = CONTEXT_WEIGHT
    return ([(c, w*v + (1-w)*b) for (c, v), (_, b) in zip(raw, base, strict=True)],
            w*states + (1-w)*h)


def ranked(scores, factors, states, limit, *, phrases=(), contextual=False, words=None):
    """Keep the best prefixes ending at each reading, merging polyphones last."""
    left, right, *gate = factors
    if gate:
        gates = 1 + np.tanh(states[:-1] @ gate[0] + states[1:] @ gate[1])
    # Word bonuses apply after the same three paths per reading as in the app.
    width = 3 if words else limit
    active = []
    for i, (chars, logits, offset) in enumerate(scores):
        order = np.argsort(-logits, kind="stable")[:K]
        ids = offset + order
        if not i:
            active = [[(float(logits[j]), chars[j])] for j in order]
        else:
            source = left[prev] * gates[i-1] if gate else left[prev]
            edge = source @ right[ids].T
            new = []
            for col, j in enumerate(order):
                options = [(value + float(edge[row, col]), text)
                           for row, pool in enumerate(active) for value, text in pool]
                options.sort(key=lambda item: -item[0])
                new.append([(value + float(logits[j]), text + chars[j])
                            for value, text in options[:width]])
            active = new
        prev = ids
    raw = {}
    for pool in active:
        for score, text in pool:
            raw[text] = max(raw.get(text, -np.inf), score)
    if not phrases and not words:
        return sorted(raw, key=raw.get, reverse=True)[:limit]
    # A whole phrase can be outside the beam. Score it with exactly the same
    # unaries and transitions. The last initial may cover multiple readings.
    weights = dict(phrases)
    for text in sorted(weights.keys() - raw.keys()):
        total = 0.
        for i, (ch, (chars, logits, offset)) in enumerate(zip(text, scores, strict=True)):
            opt = []
            for j, c in enumerate(chars):
                if c == ch:
                    edge = 0.
                    if i:
                        source = left[previous] * gates[i-1] if gate else left[previous]
                        edge = source @ right[offset+j]
                    opt.append((total + edge + logits[j], offset+j))
            if not opt:
                total = -np.inf
                break
            total, previous = max(opt)
        raw[text] = total
    span = 4.5 if contextual else 2.4
    best = max(raw.values())
    # An initial spans several buckets. The caller passes the coefficient
    # for complete/partial keys in the term weights.
    def value(text):
        gap = float(raw[text] - best)
        base = gap / np.sqrt(1 + (gap/span)**2) if np.isfinite(gap) else -span
        common = bonus(text, words) if words else 0.
        return base + weights.get(text, 0.) + common, raw[text]
    return sorted(raw, key=value, reverse=True)[:limit]


def decode(scores, factors, states=None):
    if len(factors) == 6:
        return decode_second(scores, factors, states)
    return ranked(scores, factors, states, 1)[0]


def decode_second(scores, factors, states):
    """Exact pair-state Viterbi with an additional distance-two interaction."""
    left, right, before, after, far_left, far_right = factors
    gates = 1 + np.tanh(states[:-1] @ before + states[1:] @ after)
    nodes, ids, back = [], [], []
    for i, (chars, logits, offset) in enumerate(scores):
        order = np.argsort(-logits, kind="stable")[:K]
        nodes.append([chars[j] for j in order])
        ids.append(offset + order)
        unary = logits[order]
        if i == 0:
            value = unary[None, :]
            continue
        edge = (left[ids[i-1]] * gates[i-1]) @ right[ids[i]].T
        if i == 1:
            value = value.T + edge + unary
        else:
            skip = far_left[ids[i-2]] @ far_right[ids[i]].T
            paths = value[:, :, None] + skip[:, None, :]
            back.append(paths.argmax(axis=0))
            value = paths.max(axis=0) + edge + unary
    path = list(np.unravel_index(value.argmax(), value.shape))[-len(nodes):]
    for trace in reversed(back):
        path.insert(0, trace[path[0], path[1]])
    return "".join(chars[j] for chars, j in zip(nodes, path))


def refine(xp, unary, edges, valid):
    """Two synchronous mean-field steps. No hard decisions between rounds."""
    logits = unary
    for _ in range(2):
        probs = xp.exp(logits - xp.max(logits, axis=-1, keepdims=True))
        probs = probs / probs.sum(axis=-1, keepdims=True) * valid[:, :, None]
        left = (probs[:, :-1, :, None] * edges).sum(axis=2)
        right = (probs[:, 1:, None, :] * edges).sum(axis=3)
        zero = xp.zeros_like(unary[:, :1])
        logits = unary + xp.concatenate([zero, left], axis=1) + xp.concatenate([right, zero], axis=1)
    return logits


def decode_refined(scores, factors, states):
    left, right, before, after = factors
    n = len(scores)
    gate = 1 + np.tanh(states[:-1] @ before + states[1:] @ after)
    ids = np.zeros((n, K), dtype=np.int32)
    unary = np.full((n, K), -1e4, dtype=np.float32)
    nodes = []
    for i, (chars, logits, offset) in enumerate(scores):
        order = np.argsort(-logits, kind="stable")[:K]
        ids[i, :len(order)] = offset + order
        unary[i, :len(order)] = logits[order]
        nodes.append([chars[j] for j in order])
    edges = (left[ids[:-1]] * gate[:, None, :]) @ right[ids[1:]].swapaxes(-1, -2)
    result = refine(np, unary[None], edges[None], np.ones((1, n), bool))
    return "".join(chars[j] for chars, j in zip(nodes, result[0].argmax(axis=1)))


def open_score(xp, unary, edges, valid, choices):
    """Marginalize complete attested paths, with a small diversity term."""
    labels, order, counts = choices
    match = labels[:, :, :, None] == order[:, None, :, :]
    present = (match.any(axis=-1) | ~valid[:, None, :]).all(axis=-1)
    cols = xp.argmax(match, axis=-1)
    batch = xp.arange(cols.shape[0])[:, None, None]
    pos = xp.arange(cols.shape[2])[None, None, :]
    node = unary[batch, pos, cols]
    edge = edges[batch, pos[:, :, :-1], cols[:, :, :-1], cols[:, :, 1:]]
    scores = (node * valid[:, None, :]).sum(axis=-1)
    scores += (edge * valid[:, None, 1:]).sum(axis=-1)
    marginal = xp.logsumexp(xp.where(present, scores, -float("inf")), axis=1)
    # Temper frequency differences, keeping less frequent attested readings viable.
    weight = xp.where(present, xp.log1p(counts.astype(xp.float32)), 0.)
    mean = (weight * scores).sum(axis=1) / weight.sum(axis=1)
    return .75 * marginal + .25 * mean


def evaluate(model, rows, factors, decoder=decode):
    stats = dict(total=0, baseline=0, joint=0, fixed=0, broken=0)
    for keys, target in rows:
        stats["total"] += 1
        raw, states = model.features(keys)
        if not raw:
            continue
        scores = [(c,v,model.code[keys[2*i:2*i+2]][2].start) for i,(c,v) in enumerate(raw)]
        answers = target if isinstance(target, set) else {target}
        old = "".join(c[v.argmax()] for c,v in raw) in answers
        new = decoder(scores, factors, states) in answers
        stats["baseline"] += old
        stats["joint"] += new
        stats["fixed"] += new and not old
        stats["broken"] += old and not new
    return stats


def train(BASE, OUT, experiment, gated, variant=None):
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
    if gated and not variant:
        with np.load(ROOT/"private/lattice-balanced/edges.npz") as weights:
            params = {k: mx.array(weights[k]) for k in ("left","right")}
        for k in ("before","after"):
            params[k] = mx.zeros((base.D,RANK))
    multi = variant in ("half", "prefix")
    second = variant == "second"
    if variant:
        if multi:
            from general.windows import Windows
            windows = Windows(cfg, np.array(allowed))
            assert windows.initials == model.cfg["initials"]
            context_limit = sum(base.DILATIONS) if variant == "prefix" else 0
            train = windows.multi_targets(train, rng, 100000, K, context_limit)
            print("conditioned rows", int((train[:, 1, 0] < 0).sum()), flush=True)
            print("multi-answer rows (full, half)", [
                int((part[:, -1, 1] > 0).sum()) for part in np.split(train, 2)
            ], flush=True)
            allowed = mx.array(windows.lattice_choices())
        else:
            train = base.adaptation(train, cfg, variant)
        with np.load(ROOT/"private/lattice-gated/edges.npz") as weights:
            params = {k: mx.array(weights[k]) for k in weights.files}
        if second:
            for k in ("left", "right"):
                params["far_"+k] = .1 * params[k]
    opt = optim.AdamW(learning_rate=.0001 if multi else .0005 if gated else .008)
    opt.init(params)

    def loss(p, ids, unary, valid, h, choices):
        # Gold is column zero. Subtract its path score from the log partition.
        source = p["left"][ids[:,:-1]]
        if gated:
            gate = 1 + mx.tanh(h[:,:-1] @ p["before"] + h[:,1:] @ p["after"])
            source = source * gate[:,:,None,:]
        edges = source @ p["right"][ids[:,1:]].swapaxes(-1,-2)
        if variant == "refine":
            logits = refine(mx, unary, edges, valid)
            return ((mx.logsumexp(logits, axis=2) - logits[:,:,0]) * valid).sum() / valid.sum()
        if second:
            skip = p["far_left"][ids[:,:-2]] @ p["far_right"][ids[:,2:]].swapaxes(-1,-2)
            alpha = unary[:,0,:,None] + edges[:,0] + unary[:,1,None,:]
            gold = alpha[:,0,0]
            for i in range(2, ids.shape[1]):
                paths = alpha[:,:,:,None] + skip[:,i-2,:,None,:]
                update = mx.logsumexp(paths, axis=1) + edges[:,i-1] + unary[:,i,None,:]
                alpha = mx.where(valid[:,i,None,None], update, alpha)
                increment = unary[:,i,0] + edges[:,i-1,0,0] + skip[:,i-2,0,0]
                gold = gold + mx.where(valid[:,i], increment, 0.)
            return (mx.logsumexp(alpha, axis=(1,2))-gold).sum()/valid.sum()
        alpha = unary[:,0]
        gold = unary[:,0,0]
        for i in range(1, ids.shape[1]):
            edge = edges[:,i-1]
            update = unary[:,i] + mx.logsumexp(alpha[:,:,None]+edge, axis=1)
            alpha = mx.where(valid[:,i,None], update, alpha)
            gold = gold + mx.where(valid[:,i], unary[:,i,0]+edge[:,0,0], 0.)
        if multi:
            gold = open_score(mx, unary, edges, valid, choices)
        return (mx.logsumexp(alpha, axis=1)-gold).sum()/valid.sum()

    grad = mx.value_and_grad(loss)

    def step(p, state, data):
        opt.state = state
        x, y = data[:,0], data[:,1]
        h = encoder.states(x) if "transformer" in model.cfg else encoder.encode(x)
        if multi:
            labels = data[:, 1:-1]
        if variant == "prefix":
            # Encode fixed Han with the keys, then start the CRF at the first
            # undecided syllable. No unary or transition loss on the prefix.
            cut = (x >= allowed.shape[0]).sum(axis=1)
            pos = mx.arange(x.shape[1])[None, :] + cut[:, None]
            valid = pos < x.shape[1]
            idx = mx.minimum(pos, x.shape[1] - 1)
            batch = mx.arange(x.shape[0])[:, None]
            x = mx.where(valid, x[batch, idx], 0)
            labels = mx.where(valid[:, None, :],
                              mx.take_along_axis(labels, idx[:, None, :], axis=-1), -1)
            y = labels[:, 0]
            h = CONTEXT_WEIGHT * h[batch, idx] + (1 - CONTEXT_WEIGHT) * encoder.states(x)
        choices = allowed[x]
        logits = mx.take_along_axis(encoder.head(h),mx.maximum(choices,0),axis=2)
        scores = mx.where(choices>=0, logits, -1e4)
        order = mx.argsort(mx.where(mx.arange(choices.shape[-1])==y[:,:,None], -1e5, -scores),axis=-1)[:,:,:K]
        ids = mx.take_along_axis(choices, order, axis=2)
        unary = mx.take_along_axis(scores, order, axis=2)
        targets = (labels, order, data[:,-1,:K]) if multi else ()
        val,g = grad(p, mx.maximum(ids,0), unary, y>=0, h, targets)
        return opt.apply_gradients(g,p), opt.state, val

    run = mx.compile(step)
    table = list(cfg["table"])
    rows = []
    for x,y in dev:
        keys = [table[i] for i in x if i]
        rows.append(("".join(keys),"".join(cfg["table"][k][j] for k,j in zip(keys,y))))
    if multi:
        from collections import defaultdict
        answers = defaultdict(set)
        for keys, text in rows:
            if len(text) >= 2:
                for n in {2, len(text)}:
                    answers[keys[:2*n]].add(text[:n])
                    answers[keys[:2*n-1]].add(text[:n])
        rows = list(answers.items())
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
        if second:
            names += ["far_left", "far_right"]
        factors = [np.array(params[k]) for k in names]
        stats = evaluate(model,rows,factors,decode_refined if variant == "refine" else decode)
        print("dev",stats,flush=True)
        if stats["joint"] > best:
            best = stats["joint"]
            np.savez(OUT/"edges.npz",**dict(zip(names,factors)))
            meta = dict(base=BASE.name,k=K,rank=RANK,epoch=epoch+1,dev=stats,variant=variant,rows=len(train))
            if multi:
                meta.update(contextWeight=CONTEXT_WEIGHT, objective="multi-path-log-frequency")
            (OUT/"config.json").write_text(json.dumps(meta))


def test_full(BASE, OUT):
    from general.eval_cursor import records
    model = Predictor(BASE)
    with np.load(OUT/"edges.npz") as weights:
        factors = [weights[k] for k in weights.files]
    rows = list(records())
    variant = json.loads((OUT/"config.json").read_text()).get("variant")
    stats = evaluate(model, rows, factors, decode_refined if variant == "refine" else decode)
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
    parser.add_argument("--adapt", choices=["control", "community", "second", "refine", "half", "prefix"])
    args = parser.parse_args()
    if args.adapt:
        args.gated = True
    if args.gated and args.base!="balanced":
        parser.error("gated uses the balanced Transformer")
    checkpoint = ROOT/"private"/("cursor-"+args.base)
    output = ROOT/"private"/("lattice" if args.base=="wide" else "lattice-balanced")
    if args.gated:
        output = ROOT/"private/lattice-gated"
    if args.adapt:
        output = ROOT / "private" / ("lattice-" + args.adapt)
    if args.test:
        test_full(checkpoint, output)
    else:
        train(checkpoint, output, args.base, args.gated, args.adapt)
