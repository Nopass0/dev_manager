"""A small offline probe used by the Dev Manager example."""

from pathlib import Path
import sys


def main():
    if Path("fixture.txt").read_text(encoding="utf-8") != "local probe\n":
        raise RuntimeError("fixture did not load from the service directory")
    args = sys.argv[1:]
    if args == ["--fail"]:
        print("DM_EXAMPLE_EXPECTED_FAILURE", file=sys.stderr)
        return 7
    if args:
        return 2
    print("DM_EXAMPLE_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
