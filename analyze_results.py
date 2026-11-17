import argparse
import tarfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from analysis.plot_results import generate_plots
from analysis.results import ARCHIVE_SUFFIXES, summarize_results, write_summaries


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze and plot downloaded FLAME benchmark results locally.")
    parser.add_argument("results", type=Path, help="Results folder or downloaded archive")
    path = parser.parse_args().results.resolve()
    if path.is_dir():
        sources = sorted(file for file in path.iterdir()
                         if file.is_file() and file.name.lower().endswith(ARCHIVE_SUFFIXES))
        sources = sources or [path]
        output_root = path / "analyzed"
    elif path.is_file() and path.name.lower().endswith(ARCHIVE_SUFFIXES):
        sources = [path]
        output_root = path.parent / "analyzed"
    else:
        parser.error(f"Expected a results folder or archive at {path}")

    failed = False
    for source in sources:
        print(f"[*] Analyzing {source}")
        try:
            results = summarize_results(source)
            if not results[0]["suite_complete"]:
                print("[*] Incomplete suite. Plotting the stages that finished.")
            output_dir = output_root / ("extracted" if source.is_dir() else source.name)
            write_summaries(results, output_dir)
            generate_plots(results, output_dir / "plots")
        except (OSError, ValueError, tarfile.TarError, KeyError, TypeError, AssertionError) as error:
            print(f"[!] Could not analyze {source}: {error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
