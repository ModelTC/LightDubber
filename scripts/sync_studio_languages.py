"""Refresh the Studio model spec for the configured LightDubber TTS backend."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime.config import DEFAULT_CONFIG, load_config
from runtime.languages import target_languages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parameters", type=Path, help="Studio lightx2v_deploy/configs/parameters.json")
    parser.add_argument("--check", action="store_true", help="Report drift without writing")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="LightDubber service configuration")
    args = parser.parse_args()
    backend = load_config(args.config)["tts_backend"]
    codes = list(target_languages(backend))
    spec = json.loads(args.parameters.read_text(encoding="utf-8"))
    fields = spec["models"]["dub"]["LightDubber"]["stages"]["single_stage"]["fields"]
    if fields["target_language"]["enum"] != codes:
        if args.check:
            parser.exit(1, f"Studio target languages differ from the {backend} catalog\n")
        fields["target_language"]["enum"] = codes
        args.parameters.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{backend}: {len(codes)} target languages in sync")


if __name__ == "__main__":
    main()
