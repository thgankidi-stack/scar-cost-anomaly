# Quickstart (offline, about 2 minutes)

```bash
pip install -e ".[explain,dashboard]"

# 1. Generate a deterministic synthetic dataset (90 days, 20 warehouses, ~160k queries)
scar generate-data --days 90 --warehouses 20 --seed 42

# 2. Detect with all five detectors (prints the run ID)
scar detect --config config.yml
#   run_id: PRI-S42-<config-hash>

# 3. Explain, remediate (DRY_RUN only) and report
scar explain   --run-id PRI-S42-<hash>
scar remediate --run-id PRI-S42-<hash> --dry-run
scar report    --run-id PRI-S42-<hash>      # -> results/runs/<run_id>/REPORT.md

# 4. Multi-seed benchmark incl. held-out generator, ablation, sensitivity, stress (~1 h)
scar benchmark --seeds 42,43,44,45,46,47,48,49,50,51
scar benchmark --seeds 42,43 --generators primary --quick   # a few minutes

# 5. Figures and dashboard
python scripts/make_figures.py
python -m streamlit run streamlit/app.py --server.port 8000
```

`scar remediate` refuses to run without `--dry-run` (exit code 2). There is no execution mode.

## Using SCAR as a library

```python
from scar.config import ScarConfig
from scar.evaluation.pipeline import run_pipeline

res = run_pipeline(ScarConfig().validate(), persist=False)
print(res["metrics"]["cahd"]["f1"], res["metrics"]["cahd"]["rca_top1"])
first = res["artifacts"]["cahd"]["explanations"][0]
print(first["root_cause_candidates"], first["query_ids"])
```

## Adding a detector

```python
import pandas as pd
from scar.detectors.core import Detector, register

@register
class MyDetector(Detector):
    name = "my_detector"
    def fit(self, train):
        self._check(train); self.med = train.groupby("warehouse_id").credits.median(); return self
    def score(self, frame):
        e = frame.warehouse_id.map(self.med)
        return pd.DataFrame({"score": frame.credits / e, "expected_credits": e}, index=frame.index)
```

Add `my_detector` to `detect.detectors` and validate it in `scar.config.DETECTORS`.
