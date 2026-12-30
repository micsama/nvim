"""Expand a trained pre-norm encoder with initially identity residual blocks."""
from copy import deepcopy

import torch
from safetensors.torch import load_file

from general.key_actions import OUT


def expand(base):
    layers = []
    for i, block in enumerate(base.layers):
        layers.append(block)
        # Insert fourteen blocks between eight trained layers. Zero each
        # residual's last projection so the starting function is unchanged.
        if i + 1 < len(base.layers):
            for _ in range(2):
                new = deepcopy(block)
                for projection in (new.self_attn.out_proj, new.linear2):
                    torch.nn.init.zeros_(projection.weight)
                    torch.nn.init.zeros_(projection.bias)
                layers.append(new)
    base.layers = torch.nn.ModuleList(layers)


def load_encoder(base, mode):
    if mode == "deep":
        expand(base)
    base.load_state_dict(load_file(OUT / (mode + "-large") / "model.safetensors"))
    return base
