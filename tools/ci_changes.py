"""All changes require the public regression suite."""
import os


def needs_tests(event, ref, paths):
    return True


if __name__ == "__main__":
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("run_tests=true", file=output)
