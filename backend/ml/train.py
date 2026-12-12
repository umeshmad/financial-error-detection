import argparse
import json
import random
import pathlib as path
import joblib
import numpy as np
import pandas as pd
import torch
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (accuracy_score, confusion_matrix, precision_recall_fscore_support, roc_auc_score)
from torch import nn
from torch.utils.data import DataLoader,TensorDataset
import features as ft

def recon_error(model, X: np.ndarray) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        x = torch.tensor(X, dtype=torch.float32, device=device)
        return ((x - model(x)) ** 2).mean(dim=1).cpu().numpy()

# settings

ap=argparse.ArgumentParser()
ap.add_argument("--processed", default="backend/ml/processed", help="output folder of preprocess.py")
ap.add_argument("--out", default="backend/models", help="where to save the models")
ap.add_argument("--percentile", type=float, default=99.0, help="threshold = this percentile of errors on NORMAL validation data" )
ap.add_argument("--epochs", type=int, default=300, help="maximum number of autoencoder training epochs")
ap.add_argument("--seed", type=int, default=42)

args=ap.parse_args()

random.seed(args.seed)
np.random.seed(args.seed)
torch.manual_seed(args.seed)

device="cuda" if torch.cuda.is_available() else "cpu"

class Autoencoder(nn.Module):
    def __init__(self, n_in:int, hidden:int=16, bottleneck:int=4, dropout:float=0.0):
        super().__init__()
        self.dropout = dropout

        self.encoder = nn.Sequential(
            nn.Linear(n_in, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 8),
            nn.ReLU(),
            nn.Linear(8, bottleneck),
        )

        self.decoder = nn.Sequential(
            nn.Linear(bottleneck, 8),
            nn.ReLU(),
            nn.Linear(8, hidden),
            nn.ReLU(),
            nn.Linear(hidden, n_in),
        )

    def forward(self, x):
        code = nn.functional.dropout(self.encoder(x), self.dropout, self.training)
        return self.decoder(code)

def train_autoencoder(Xtr, Xval, epoches, hidden=16, bottleneck=4, lr=1e-3, dropout=0.0):
    model = Autoencoder(Xtr.shape[1], hidden, bottleneck, dropout).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    loss_fn = nn.MSELoss()
    loader = DataLoader(
        TensorDataset(torch.tensor(Xtr, dtype=torch.float32)),
        batch_size=64,
        shuffle=True,
    )
    best, best_state, wait, patience = np.inf, None, 0, 25

    for epoch in range(1, epoches + 1):
        model.train()
        for (xb,) in loader:
            xb = xb.to(device)
            opt.zero_grad()
            loss_fn(model(xb), xb).backward()
            opt.step()

        val = float(recon_error(model, Xval).mean())
        if val < best - 1e-6:
            best, wait = val, 0
            best_state = {
                key: value.detach().cpu().clone()
                for key, value in model.state_dict().items()
            }
        else:
            wait += 1

        if epoch % 20 == 0 or epoch == 1:
            print(
                f"  epoch {epoch:3d}  validation loss {val:.5f} "
                f"(best {best:.5f})"
            )
        if wait >= patience:
            print(f"  early stop at epoch {epoch}")
            break

    if best_state is not None:
        model.load_state_dict(best_state)
    return model


def metrics(name, y, flag, score):
    precision, recall, f1, _ = precision_recall_fscore_support(
        y, flag, average="binary", zero_division=0
    )
    tn, fp, fn, tp = confusion_matrix(y, flag, labels=[0, 1]).ravel()
    result = {
        "precision": round(float(precision), 4),
        "recall": round(float(recall), 4),
        "f1": round(float(f1), 4),
        "accuracy": round(float(accuracy_score(y, flag)), 4),
        "tp": int(tp),
        "fp": int(fp),
        "tn": int(tn),
        "fn": int(fn),
    }
    if score is not None and len(set(y)) == 2:
        result["roc_auc"] = round(float(roc_auc_score(y, score)), 4)

    print(
        f"  {name:<16} precision {result['precision']:.3f}  "
        f"recall {result['recall']:.3f}  F1 {result['f1']:.3f}  "
        f"accuracy {result['accuracy']:.3f}  "
        f"(TP {tp}, FP {fp}, TN {tn}, FN {fn})"
    )
    return result

def main():
    proc,out_dir=path.Path(args.processed),path.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"torch {torch.__version__}, device: {device}")

    best_params_path = proc / "best_params.json"
    params = {"hidden": 16, "bottleneck": 4, "dropout": 0.0, "lr": 1e-3, "percentile": args.percentile}
    if best_params_path.exists():
        params.update(json.loads(best_params_path.read_text())["best_params"])
        print("using tuned parameters:", params)

    cfg=json.loads((proc/"preprocess_config.json").read_text())
    scaler=joblib.load((proc/"scaler.joblib"))
    Xtr, Xva, Xte=(np.load(proc/f"X_{k}.npy")for k in ("train","val","test"))
    y=np.load(proc/"y_test.npy")

    cols = cfg["features"]
    print("features used:", cols)
    print(f"train normal: {len(Xtr)}  validation normal: {len(Xva)}  "
          f"test: {len(Xte)} (errors in test: {int(y.sum())})")

    print("\nTraining Autoencoder ...")
    ae = train_autoencoder(
        Xtr, Xva, args.epochs, params["hidden"], params["bottleneck"],
        params["lr"], params["dropout"]
    )
    ae_thr = float(np.percentile(recon_error(ae, Xva), params["percentile"]))

    # Isolation Forest
    print("\nTraining Isolation Forest ...")
    iso=IsolationForest(n_estimators=300,random_state=args.seed).fit(Xtr)
    if_score=lambda X:-iso.score_samples(X)
    if_thr = float(np.percentile(if_score(Xva), params["percentile"]))
    print(f"\nthresholds (percentile {params['percentile']}): autoencoder {ae_thr:.5f}, "
          f"isolation forest {if_thr:.5f}")
    

    sanity = {}
    probe = pd.read_csv(proc / "val_raw.csv")
    for c in ("payment", "total"):
        if c in probe:
            probe[c] = probe[c] * 10
    if "payment" in probe or "total" in probe:
        Xp = ft.transform(probe, cols, cfg["medians"], scaler)
        sanity = {"autoencoder_flagged": round(float((recon_error(ae, Xp) > ae_thr).mean()), 4),
                  "isolation_forest_flagged": round(float((if_score(Xp) > if_thr).mean()), 4)}
        print("sanity check (payment/total x10 on validation rows), share flagged:", sanity)

    # evaluation on the untouched test split
    result = {"validation_false_positive_target": round(100 - params["percentile"], 2)}
    ae_s, if_s = recon_error(ae, Xte), if_score(Xte)
    ae_f, if_f = (ae_s > ae_thr).astype(int), (if_s > if_thr).astype(int)
    print("\nTEST SPLIT RESULTS")
    if y.sum() > 0 and (y == 0).sum() > 0:
        result["autoencoder"] = metrics("Autoencoder", y, ae_f, ae_s)
        result["isolation_forest"] = metrics("Isolation Forest", y, if_f, if_s)
        result["combined_either"] = metrics("Either flags", y, np.maximum(ae_f, if_f), None)
    else:
        n = int((y == 0).sum())
        print(f"  The test split has no labelled errors yet, so precision/recall cannot be computed.\n"
              f"  False-positive rate on {n} normal test rows: "
              f"autoencoder {ae_f[y == 0].mean():.3f}, isolation forest {if_f[y == 0].mean():.3f}")
        result["test_false_positive_rate"] = {"autoencoder": round(float(ae_f[y == 0].mean()), 4),
                                              "isolation_forest": round(float(if_f[y == 0].mean()), 4)}

    # save everything the backend needs
    torch.save(ae.cpu().state_dict(), out_dir / "autoencoder.pt")
    joblib.dump(scaler, out_dir / "scaler.joblib")           # copy for the backend
    joblib.dump(iso, out_dir / "isolation_forest.joblib")
    config = {"features": cols, "medians": cfg["medians"], "n_in": len(cols),
              "hidden": params["hidden"], "bottleneck": params["bottleneck"],
              "dropout": params["dropout"], "learning_rate": params["lr"],
              "percentile": params["percentile"], "autoencoder_threshold": ae_thr,
              "isolation_forest_threshold": if_thr, "seed": args.seed,
              "torch_version": torch.__version__,
              "train_rows": len(Xtr), "validation_rows": len(Xva), "test_rows": len(Xte)}
    (out_dir / "config.json").write_text(json.dumps(config, indent=2))
    (out_dir / "metrics.json").write_text(json.dumps({"sanity_check": sanity, **result}, indent=2))
    print(f"\nSaved to {out_dir}: autoencoder.pt, scaler.joblib, isolation_forest.joblib, config.json, metrics.json")


if __name__ == "__main__":
    main()



