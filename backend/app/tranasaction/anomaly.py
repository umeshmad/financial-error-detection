import json
from pathlib import Path
import os
import joblib
import pandas as pd
from ...ml import features
from .checks import INVOICE_TYPES

MODEL_DIR=Path(os.getenv("MODEL_DIR","models"))
DOC_TYPE_MAP = {"purchase_invoice": "supplier_invoice"}
_cache={}

def load():
    if _cache:
        return _cache
    import torch
    from torch import nn

    config = json.loads((MODEL_DIR / "config.json").read_text())

    class Autoencoder(nn.Module):
        def __init__(self,n_in,hidden,bottleneck):
            super().__init__()
            self.encoder=nn.Sequential(nn.Linear(n_in,hidden),
                                       nn.ReLU(),
                                       nn.Linear(hidden,8),
                                       nn.ReLU(),
                                       nn.Linear(8,bottleneck))
            
            self.decoder=nn.Sequential(nn.Linear(bottleneck,8),
                                       nn.ReLU(),
                                       nn.Linear(8,hidden),
                                       nn.ReLU(),
                                       nn.Linear(hidden,n_in))
        
        def forward(self,x):
            return self.decoder(self.encoder(x))
        
    ae=Autoencoder(config["n_in"],
                   config["hidden"],
                   config["bottleneck"])
    
    ae.load_state_dict(torch.load(MODEL_DIR/"autoencoder.pt",map_location="cpu"))
    ae.eval()
    def ae_error(X):
        with torch.no_grad():
            x=torch.tensor(X,dtype=torch.float32)
            return((x-ae(x))**2).mean(dim=1).cpu().numpy()
    _cache.update(
        config=config,
        ae_error=ae_error,
        scaler=joblib.load(MODEL_DIR/"scaler.joblib"),
        iso=joblib.load(MODEL_DIR / "isolation_forest.joblib"))
    return _cache

def model_input(doc_type,data):
    if doc_type in INVOICE_TYPES:
        items=data.get("lines",[])
        return {"doc_type": DOC_TYPE_MAP.get(doc_type, doc_type), "subtotal": data.get("subtotal"),
                "tax": data.get("tax"), "total": data.get("total"), "num_line_items": len(items),
                "quantity": sum(i["qty"] or 0 for i in items) if items else None,
                "unit_price": items[0]["unit_price"] if items else None}
    if doc_type=="bank_statement":
        return {"doc_type": "bank_statement", "balance": data.get("closing_balance"),
                "num_line_items": len(data.get("transactions", []))}
    return None

def score(rows):
    m = load()
    config = m["config"]
    X = features.transform(pd.DataFrame(rows), config["features"], config["medians"], m["scaler"])
    ae_scores = m["ae_error"](X)
    if_scores = -m["iso"].score_samples(X)
    results = []
    for a, i in zip(ae_scores, if_scores):
        results.append({"ae_score": float(a), "if_score": float(i),
                        "ae_flag": bool(a > config["autoencoder_threshold"]),
                        "if_flag": bool(i > config["isolation_forest_threshold"])})
    return results
def score_transaction(transaction, data):
    row = model_input(transaction.doc_type, data)
    if row is None:
        return
    result = score([row])[0]
    transaction.ae_score = result["ae_score"]
    transaction.if_score = result["if_score"]
    transaction.anomaly = result["ae_flag"] or result["if_flag"]

            
        



