"""Process a single file locally and verify exported report/output pairs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from redact import pipeline
from redact.gate import GateConfig
from redact.runtime import restrict_network
from redact.verify import verify_report
from redact.writers.pdf import OversizedPDFRedaction


def _write(path, content):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--level", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--types", nargs="+", help="Canonical categories to include")
    parser.add_argument("--annotate", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--verify", type=Path, metavar="REPORT",
                        help="Authenticate a signed report and match the output file")
    args = parser.parse_args(argv)
    try:
        limit = GateConfig.from_env().max_input_bytes
        if args.verify:
            if args.verify.stat().st_size > 1024 * 1024:
                raise ValueError
            report = json.loads(args.verify.read_bytes())
            with args.file.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if not verify_report(report) or report["output_hash"] != digest:
                raise ValueError
            print("Report signature and output hash match.")
            return 0
        with args.file.open("rb") as stream:
            data = stream.read(limit + 1)
        settings = pipeline.options_for(dict(level=args.level, enabled_types=args.types,
                                             annotate=args.annotate))
        result = pipeline.process(data, args.file.name, **settings)
        args.out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = args.out_dir / ("document." + result.ext)
        report_path = args.out_dir / "report.json"
        if path.exists() or report_path.exists():
            raise FileExistsError
        _write(report_path, json.dumps(result.report, indent=2).encode())
        _write(path, result.data)
        count = result.report["residual_risk"]
        print(f"Saved output and {result.report['signature_status']} report. Residual detections {count}.")
        return 2 if count else 0
    except FileExistsError:
        print("Choose a new output directory. Existing files will not be replaced.", file=sys.stderr)
    except OversizedPDFRedaction:
        print("A detection covered nearly an entire PDF page. No output saved.", file=sys.stderr)
    except Exception:
        print("Operation failed. Check file format, model setup, report key and permissions.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    restrict_network()
    sys.exit(main())
