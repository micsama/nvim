"""Bidirectional key encoder of the joint transducer. Weight names and layout
are those of the original denoising experiment in key_denoise."""
import torch
from torch import nn
from torch.nn import functional as F

from training.model.key_actions import START

# Width, layers. Six or eight 48-wide heads on larger models.
SIZES = {"small": (192, 4), "medium": (288, 6), "large": (384, 8)}
MASK, CONT = 0, 1


class Denoiser(nn.Module):
    def __init__(self, abc, size, *, depth=None):
        super().__init__()
        self.abc = abc
        width, layers = SIZES[size]
        self.symbols = nn.Embedding(len(abc.tokens), width)
        self.pos = nn.Embedding(97, width)
        self.noise = nn.Linear(1, width)
        self.layers = nn.ModuleList(nn.TransformerEncoderLayer(
            width, width//48, 3*width, dropout=.1, batch_first=True, norm_first=True)
            for _ in range(layers if depth is None else depth))
        self.norm = nn.LayerNorm(width)
        self.out = nn.Linear(width, len(abc.tokens))
        lookup = torch.zeros(128, 128, dtype=torch.long)
        for k, idx in abc.index.items():
            if k:
                lookup[abc.ids[k[0]], abc.ids[k[1]] if len(k) > 1 else 0] = idx
        self.register_buffer("lookup", lookup, persistent=False)
        # Slot 0 copies, 1 continues, slots >=2 emit a legal Han character.
        base = torch.from_numpy(abc.legal())
        self.register_buffer("legal", torch.cat([base[:, :1], torch.ones_like(base[:, :1]),
                                                base[:, 1:]], 1), persistent=False)

    def layout(self, ids):
        active = (ids == START).cumsum(1).bool() & (ids != START) & (ids != 0)
        raw = ids.masked_fill(~active, 0)
        code = self.lookup[raw, F.pad(raw[:, 1:], (0, 1))]
        return active, code

    def encode(self, ids, visible, t):
        x = self.symbols(ids) + self.pos(torch.arange(ids.size(1), device=ids.device))
        x = x + self.symbols(visible) + self.noise(t.float().unsqueeze(-1))
        for layer in self.layers:
            x = layer(x, src_key_padding_mask=ids.eq(0))
        return self.norm(x)

    def scores(self, hidden, code):
        logits = self.out(hidden)
        allowed = self.legal[code]
        return logits.gather(-1, allowed.clamp_min(0)).masked_fill(allowed < 0, -torch.inf).float()

    def predict(self, ids, code, visible, t):
        return self.scores(self.encode(ids, visible, t), code)

    def targets(self, batch):
        ids, pos, _, _, labels = batch.long().unbind(1)
        active, code = self.layout(ids)
        # The unused positions in pos all point to 0, outside the raw suffix.
        slots = torch.where(labels > 0, labels + 1, 0)
        truth = torch.full_like(ids, CONT).scatter_(1, pos, slots).masked_fill(~active, 0)
        return ids, active, code, truth

    def forward(self, batch):
        ids, active, code, truth = self.targets(batch)
        # Sample a masking probability for each example, including fully hidden starts.
        t = torch.rand((len(ids), 1), device=ids.device) if self.training else torch.ones_like(ids[:, :1])
        t = torch.where(t > .75, 1., t)
        masked = active & (torch.rand_like(ids, dtype=torch.float32) < t)
        values = self.legal[code, truth]
        visible = torch.where(active & ~masked, torch.where(truth == 0, ids, values), MASK)
        scores = self.predict(ids, code, visible, t)
        loss = F.cross_entropy(scores.flatten(0, 1), truth.masked_fill(~masked, -100).flatten(),
                               reduction="sum")
        return loss / masked.sum().clamp_min(1)
