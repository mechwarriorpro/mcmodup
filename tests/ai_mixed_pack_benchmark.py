"""Run the native rewrite backend on the same eight pins as the deterministic benchmark."""

import argparse
from pathlib import Path

from mcmodup.rewrite import Options
from mcmodup.rewrite_ai import Endpoint
from mcmodup.rewrite_pack import PACK_REPORT, rewrite_pack
from mcmodup.runtime import file_digest
from mixed_legacy_pack_smoke import ORIGINALS, prepare_voltz
from updater_sample import fingerprints


def main(args: argparse.Namespace) -> int:
    root = args.scratch.resolve()
    source = root / "legacy"
    prepare_voltz(root)
    before = fingerprints(source)
    for original in ORIGINALS:
        if not (source / original.label).is_file() or file_digest(source / original.label) != original.sha256:
            raise ValueError(f"Missing or wrong original {original.label!r}; use the exact mixed-pack workflow pins")
    endpoint = Endpoint(args.api_base, args.model, args.api_key_env)
    options = Options(output=args.output, vineflower=args.vineflower, oracle=args.oracle,
                      allow_preview=args.allow_unverified_preview, context_chars=args.context_chars, attempts=args.attempts)
    report = rewrite_pack(source, options, endpoint, [item.label for item in ORIGINALS], args.pack_oracle)
    assert fingerprints(source) == before, "The rewrite modified original inputs"
    assert len(report["originals"]) == len(ORIGINALS) and all(row["sha256"] == original.sha256
        for row, original in zip(report["originals"], ORIGINALS, strict=True))
    assert not report["parity_verified"]
    print(f"Passed individual gates: {report['candidate_count']}/{len(ORIGINALS)}. Staged together: {report['staged_count']}/{len(ORIGINALS)}.")
    print(f"Full one-to-one parity is not established. See {args.output / PACK_REPORT}.")
    return int(not report["ready"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=Path, help="mixed-pack fixture root (voltz.zip and legacy/mods with the pinned input JARs)")
    parser.add_argument("--vineflower", type=Path, required=True)
    parser.add_argument("--api-base", required=True, help="authorized endpoint receiving original decompiled code")
    parser.add_argument("--model", required=True)
    parser.add_argument("--api-key-env")
    parser.add_argument("--oracle", type=Path)
    parser.add_argument("--pack-oracle", type=Path)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--context-chars", type=int, default=120_000)
    parser.add_argument("--allow-unverified-preview", action="store_true")
    parser.add_argument("-o", "--output", type=Path, required=True)
    raise SystemExit(main(parser.parse_args()))
