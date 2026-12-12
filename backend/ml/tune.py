import argparse
import itertools
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.model_selection import KFold
ap = argparse.ArgumentParser()
ap.add_argument("--processed", default="backend/ml/processed", help="output folder of preprocess.py")
ap.add_argument("--quick", action="store_true", help="try only 8 settings instead of 54 (much faster)")
ap.add_argument("--trials", type=int, default=0, help="range-based (random) search with this many trials; 0 = the fixed grid")
ap.add_argument("--folds", type=int, default=5)
ap.add_argument("--seed", type=int, default=42)
PERCENTILES = [90, 95, 97, 99]  
RANGES = {"hidden": (8, 64), "bottleneck": (2, 8), "dropout": (0.0, 0.3), "lr": (1e-4, 1e-2), "percentile": (90.0, 99.0)}
def train_ae(Xtr, Xval, hidden, bottleneck, lr, dropout, seed=42, max_epochs=150, patience=15):
    # Trains one autoencoder and returns a function: error_of(X) -> one error number per row.
    import torch  # imported here so the rest of this file works without torch
    from torch import nn
    from torch.utils.data import DataLoader, TensorDataset
    torch.manual_seed(seed)
    class Autoencoder(nn.Module):
        def __init__(self, n_in):
            super().__init__()
            self.encoder = nn.Sequential(nn.Linear(n_in, hidden), nn.ReLU(), nn.Linear(hidden, 8), nn.ReLU(), nn.Linear(8, bottleneck))
            self.decoder = nn.Sequential(nn.Linear(bottleneck, 8), nn.ReLU(), nn.Linear(8, hidden), nn.ReLU(), nn.Linear(hidden, n_in))
        def forward(self, x):
            code = self.encoder(x)
            code = nn.functional.dropout(code, dropout, self.training)  # dropout on the bottleneck, switched off when scoring
            return self.decoder(code)
    model = Autoencoder(Xtr.shape[1])
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = nn.MSELoss()
    loader = DataLoader(TensorDataset(torch.tensor(Xtr, dtype=torch.float32)), batch_size=64, shuffle=True)
    def error_of(X):
        model.eval()
        with torch.no_grad():
            x = torch.tensor(X, dtype=torch.float32)
            return ((x - model(x)) ** 2).mean(dim=1).numpy()
    best, best_state, wait = np.inf, None, 0
    for epoch in range(max_epochs):
        model.train()
        for (batch,) in loader:
            optimizer.zero_grad()
            loss_fn(model(batch), batch).backward()
            optimizer.step()
        val_loss = float(error_of(Xval).mean())  # early stopping: stop when validation stops improving
        if val_loss < best - 1e-6:
            best, wait = val_loss, 0
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        else:
            wait += 1
        if wait >= patience:
            break
    model.load_state_dict(best_state)
    return error_of
def score_flags(y_true, flagged):
    # Compares the model's flags with the answer key.
    tp = int(((flagged == 1) & (y_true == 1)).sum())
    fp = int(((flagged == 1) & (y_true == 0)).sum())
    fn = int(((flagged == 0) & (y_true == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}
def evaluate(error_of, Xval, X, y, percentile):
    # The cut-off comes from NORMAL validation data only, exactly like train.py.
    threshold = np.percentile(error_of(Xval), percentile)
    return score_flags(y, (error_of(X) > threshold).astype(int))
def main():
    args = ap.parse_args()
    folder = Path(args.processed)
    Xtr, Xva, Xte = (np.load(folder / f"X_{k}.npy") for k in ("train", "val", "test"))
    yte = np.load(folder / "y_test.npy")
    scenarios = pd.read_csv(folder / "test_ids.csv")["scenario_id"].to_numpy()

    rng = np.random.default_rng(args.seed)
    unique = np.unique(scenarios)
    rng.shuffle(unique)
    tune_mask = np.isin(scenarios, unique[: len(unique) // 2])
    Xtune, ytune, Xfinal, yfinal = Xte[tune_mask], yte[tune_mask], Xte[~tune_mask], yte[~tune_mask]
    print(f"tune half: {len(ytune)} rows ({int(ytune.sum())} errors) | final half: {len(yfinal)} rows ({int(yfinal.sum())} errors)")
    
    if args.trials > 0:
        pick = np.random.default_rng(args.seed + 1)
        grid = []
        for _ in range(args.trials):
            hidden = int(pick.integers(RANGES["hidden"][0], RANGES["hidden"][1] + 1))
            bottleneck = int(pick.integers(RANGES["bottleneck"][0], RANGES["bottleneck"][1] + 1))
            dropout = round(float(pick.uniform(*RANGES["dropout"])), 2)
            lr = float(f"{10 ** pick.uniform(np.log10(RANGES['lr'][0]), np.log10(RANGES['lr'][1])):.2e}")  # log scale: 0.0001 and 0.001 are equally likely
            percentile = round(float(pick.uniform(*RANGES["percentile"])), 1)
            grid.append((hidden, bottleneck, dropout, lr, [percentile]))
    else:
        if args.quick:
            combos = itertools.product([16, 32], [4, 8], [0.0, 0.1], [1e-3])
        else:
            combos = itertools.product([8, 16, 32], [2, 4, 8], [0.0, 0.1, 0.2], [1e-3, 3e-3])
        grid = [(h, b, d, l, PERCENTILES) for h, b, d, l in combos]
    results = []
    for number, (hidden, bottleneck, dropout, lr, percentiles) in enumerate(grid, 1):
        error_of = train_ae(Xtr, Xva, hidden, bottleneck, lr, dropout, args.seed)
        for percentile in percentiles:
            r = evaluate(error_of, Xva, Xtune, ytune, percentile)
            results.append({"hidden": hidden, "bottleneck": bottleneck, "dropout": dropout, "lr": lr, "percentile": percentile, **r})
        best_so_far = max(r["f1"] for r in results)
        print(f"  trained {number}/{len(grid)}  (hidden {hidden}, bottleneck {bottleneck}, dropout {dropout}, lr {lr})  best F1 so far {best_so_far:.3f}")
    table = pd.DataFrame(results).sort_values("f1", ascending=False)
    table.to_csv(folder / "tuning_results.csv", index=False)
    print("\nTOP 5 SETTINGS (scored on the tune half):")
    print(table.head(5).round(3).to_string(index=False))
    best = table.iloc[0]
    params = {"hidden": int(best["hidden"]), "bottleneck": int(best["bottleneck"]), "dropout": float(best["dropout"]),
              "lr": float(best["lr"]), "percentile": float(best["percentile"])}
    error_of = train_ae(Xtr, Xva, params["hidden"], params["bottleneck"], params["lr"], params["dropout"], args.seed)
    final = evaluate(error_of, Xva, Xfinal, yfinal, params["percentile"])
    print("\nFINAL HALF with the best setting:", {k: round(v, 3) for k, v in final.items()})
    pool = np.vstack([Xtr, Xva])
    fold_scores = []
    for fold, (train_idx, hold_idx) in enumerate(KFold(args.folds, shuffle=True, random_state=args.seed).split(pool), 1):
        error_of = train_ae(pool[train_idx], pool[hold_idx], params["hidden"], params["bottleneck"], params["lr"], params["dropout"], args.seed)
        r = evaluate(error_of, pool[hold_idx], Xfinal, yfinal, params["percentile"])
        fold_scores.append(r)
        print(f"  fold {fold}/{args.folds}: precision {r['precision']:.3f} recall {r['recall']:.3f} F1 {r['f1']:.3f}")
    summary = {k: (round(float(np.mean([s[k] for s in fold_scores])), 3), round(float(np.std([s[k] for s in fold_scores])), 3)) for k in ("precision", "recall", "f1")}
    print("\nK-FOLD (mean, spread):", summary)
    (folder / "best_params.json").write_text(json.dumps({"best_params": params, "final_half": final, "kfold_mean_std": summary}, indent=2))
    print("\nsaved tuning_results.csv and best_params.json in", folder)
    print(f'\nNEXT: python backend/ml/train.py --processed "{args.processed}" --epochs 300 '
          "(best parameters are loaded automatically)")
if __name__ == "__main__":
    main()