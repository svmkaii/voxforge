"""CLI for real RVC file conversion and matched CPU/DirectML measurements."""

import argparse
import json
from pathlib import Path

from voxforge.config import data_directory
from voxforge.offline import convert_file
from voxforge.storage import Store

parser = argparse.ArgumentParser(description="Conversion RVC locale d'un extrait WAV/FLAC autorisé")
parser.add_argument("source", type=Path)
parser.add_argument("destination", type=Path)
parser.add_argument("--model-id", required=True)
parser.add_argument("--benchmark-directml", action="store_true")
args = parser.parse_args()
store = Store(data_directory())
try:
    profile = store.profile().model_copy(update={"model_id": args.model_id})
    if args.benchmark_directml:
        results = {}
        for name, gpu, required in [("CPU", -1, False), ("DirectML", 0, True)]:
            candidate = profile.model_copy(update={"gpu_id": gpu, "require_directml": required})
            output = args.destination.with_name(f"{args.destination.stem}-{name}.wav")
            results[name] = convert_file(args.source, output, candidate, store)
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        print(
            json.dumps(
                convert_file(args.source, args.destination, profile, store), ensure_ascii=False, indent=2
            )
        )
finally:
    store.close()
