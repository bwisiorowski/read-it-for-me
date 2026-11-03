import json
import sys
import time
from pathlib import Path

import numpy as np

from rag import llm

EMB_DIR = Path(__file__).resolve().parents[1] / "data" / "emb"

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m rag.build_index data/units/chunks2000.json")
    path = Path(sys.argv[1])
    if not path.is_file():
        sys.exit(f"file not found: {path}")
    units = json.loads(path.read_text(encoding="utf-8"))
    start = time.perf_counter()
    try:
        vectors = llm.embed([unit.get("embed_text", unit["text"]) for unit in units])  # rag.chunk --prefix
    except llm.LLMError as e:
        sys.exit(str(e))
    EMB_DIR.mkdir(parents=True, exist_ok=True)
    np.save(EMB_DIR / f"{path.stem}.npy", vectors)
    index = {"model": llm.EMBED_MODEL, "units": units}
    (EMB_DIR / f"{path.stem}.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{path.stem}: {vectors.shape[0]} units, dim {vectors.shape[1]}, {llm.EMBED_MODEL}, "
          f"{time.perf_counter() - start:.1f} s, saved to {EMB_DIR}")
