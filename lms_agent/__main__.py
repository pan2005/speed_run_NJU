import argparse

from .agents.orchestrator import Orchestrator


def _print_progress(stage: str, percent: int, message: str):
    width = 24
    filled = int(width * max(0, min(percent, 100)) / 100)
    bar = "#" * filled + "-" * (width - filled)
    print(f"[{bar}] {percent:>3}% {stage:<8} {message}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["full", "todo", "draft"], default="full")
    args = parser.parse_args()
    result = Orchestrator().run(progress=_print_progress, stage=args.stage)
    print("")
    print(f"Pending tasks: {result['count']}")
    print(f"Index: {result['index_path']}")


if __name__ == "__main__":
    main()
