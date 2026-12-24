"""Legacy benchmark entry point.

Intent accuracy is no longer measured because the host does not classify user
requests. Use provider contract tests and A2UI validation instead.
"""
import sys


def main() -> int:
    print("Skipped: semantic intent classification was removed; run pytest tests/backend instead.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
