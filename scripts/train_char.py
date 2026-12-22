"""Эксперимент с символьным кодировщиком и декодировщиком на CPU."""
import json
import random

import torch
from torch import nn
from torch.nn.utils.rnn import pad_sequence
from sklearn.model_selection import train_test_split

from scripts.replacements import OUT, SEED, transfer


class Translator(nn.Module):
    def __init__(self, count):
        super().__init__()
        self.embedding = nn.Embedding(count, 32, padding_idx=0)
        self.encoder = nn.GRU(32, 96, batch_first=True)
        self.decoder = nn.GRU(32, 96, batch_first=True)
        self.output = nn.Linear(96, count)

    def encode(self, inputs):
        states, _ = self.encoder(self.embedding(inputs))
        lengths = inputs.ne(0).sum(1)
        return states[torch.arange(len(inputs)), lengths - 1].unsqueeze(0)

    def forward(self, inputs, prefix):
        decoded, _ = self.decoder(self.embedding(prefix), self.encode(inputs))
        return self.output(decoded)

    @torch.no_grad()
    def generate(self, inputs, alphabet, limit):
        state = self.encode(inputs)
        tokens = torch.ones(len(inputs), 1, dtype=torch.long)
        strings = [""] * len(inputs)
        done = set()
        for _ in range(limit):
            decoded, state = self.decoder(self.embedding(tokens), state)
            tokens = self.output(decoded).argmax(-1)
            for i, token in enumerate(tokens[:, 0].tolist()):
                if token == 2:
                    done.add(i)
                elif i not in done and token >= 4:
                    strings[i] += alphabet[token]
            if len(done) == len(inputs):
                break
        return strings


def train(groups, predict):
    torch.manual_seed(SEED)
    torch.set_num_threads(2)
    rng = random.Random(SEED)
    fit, stop = train_test_split(groups, test_size=0.1, random_state=SEED,
                                 stratify=[g["sheet"] for g in groups])
    alphabet = ["", "", "", ""] + sorted(set("".join(g["query"] + g["first"] for g in fit)))
    vocabulary = {char: i for i, char in enumerate(alphabet)}

    def sequence(text):
        return torch.tensor([vocabulary.get(c, 3) for c in text] + [2])

    def batch(rows):
        inputs = pad_sequence([sequence(q) for q, _ in rows], batch_first=True)
        outputs = pad_sequence([torch.cat((torch.tensor([1]), sequence(a))) for _, a in rows],
                               batch_first=True)
        return inputs, outputs

    model = Translator(len(alphabet))
    optimizer = torch.optim.Adam(model.parameters(), lr=0.006)
    criterion = nn.CrossEntropyLoss(ignore_index=0)

    def loss(rows):
        inputs, answers = batch(rows)
        logits = model(inputs, answers[:, :-1])
        return criterion(logits.transpose(1, 2), answers[:, 1:])

    examples = [(g["query"], g["first"]) for g in fit]
    stopping = [(g["query"], g["first"]) for g in stop]
    best = float("inf")
    for epoch in range(18):
        augmented = []
        for query, answer in examples:
            pos = rng.randrange(len(query))
            noisy = (query[:pos] + query[pos + 1:]).replace("х", "x")
            augmented.append((noisy, answer))
        rows = examples + augmented
        rng.shuffle(rows)
        for start in range(0, len(rows), 48):
            optimizer.zero_grad()
            error = loss(rows[start:start + 48])
            error.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
        with torch.no_grad():
            score = loss(stopping).item()
        print(epoch + 1, round(score, 4), flush=True)
        if score < best:
            best, best_epoch = score, epoch
            weights = {k: v.clone() for k, v in model.state_dict().items()}
        elif epoch - best_epoch >= 3:
            break
    model.load_state_dict(weights)
    model.eval()
    inputs = pad_sequence([sequence(q) for q in predict], batch_first=True)
    strings = model.generate(inputs, alphabet, max(len(a) for _, a in examples) + 1)
    return [transfer(q, a) for q, a in zip(predict, strings)], weights, alphabet, best_epoch + 1


def main():
    groups = [json.loads(line) for line in (OUT / "train.jsonl").read_text(encoding="utf8").splitlines()]
    queries = [json.loads(line)["query"] for line in (OUT / "validation.jsonl").read_text(encoding="utf8").splitlines()]
    answers, weights, alphabet, epoch = train(groups, queries)
    torch.save(dict(weights=weights, alphabet=alphabet, epoch=epoch), OUT / "char.pt")
    (OUT / "char-validation.json").write_text(json.dumps(dict(zip(queries, answers)), ensure_ascii=False),
                                             encoding="utf8")


if __name__ == "__main__":
    main()
