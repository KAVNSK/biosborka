#!/usr/bin/env bash
# Optional recognition environments, based on the notebook. Not exercised in the integration test.
set -euo pipefail
BASE="${1:-$PWD/ocsr_runtime}"
mkdir -p "$BASE"
BASE="$(cd "$BASE" && pwd)"
command -v uv >/dev/null || { echo 'Install uv first (python -m pip install uv)'; exit 1; }
uv python install 3.10
for name in segmentation decimer molscribe; do uv venv "$BASE/$name" --python 3.10; done
uv pip install --python "$BASE/segmentation/bin/python" decimer-segmentation
uv pip install --python "$BASE/segmentation/bin/python" 'numpy==1.26.4' 'opencv-python==4.11.0.86'
uv pip install --python "$BASE/decimer/bin/python" decimer
uv pip install --python "$BASE/molscribe/bin/python" 'torch==1.13.1' 'torchvision==0.14.1' 'numpy==1.26.4' 'opencv-python==4.11.0.86' molscribe huggingface_hub
"$BASE/molscribe/bin/python" - "$BASE" <<'PY'
import sys,json
from pathlib import Path
from huggingface_hub import hf_hub_download
base=Path(sys.argv[1]); ck=hf_hub_download(repo_id='yujieq/MolScribe',filename='swin_base_char_aux_1m.pth',local_dir=str(base/'models'))
config=dict(segmentation_python=str(base/'segmentation/bin/python'),decimer_python=str(base/'decimer/bin/python'),molscribe_python=str(base/'molscribe/bin/python'),molscribe_checkpoint=ck,accept_consensus=False,excel_single_structure=False)
(base/'ocsr_config.json').write_text(json.dumps(config,indent=2))
print(base/'ocsr_config.json')
PY
