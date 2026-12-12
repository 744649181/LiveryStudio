"""Run the community package's local stdio server."""
import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path.home() / "LiveryStudio" / "output")
    args = parser.parse_args()
    tools = Path(__file__).resolve().parent / "tools"
    if not (tools / "agent_mcp.py").is_file():
        parser.exit(2, "Unpack the built plugin ZIP, or use studio.py --mcp from the source checkout.\n")
    sys.path.insert(0, str(tools))
    from agent_mcp import serve

    serve(args.output_dir)


if __name__ == "__main__":
    main()
