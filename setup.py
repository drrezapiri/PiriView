"""Stage the canonical repository documentation in wheels without maintaining copies."""
from pathlib import Path
from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithHelp(build_py):
    def run(self):
        super().run()
        target = Path(self.build_lib) / "piriview" / "help_data"
        for pattern in ("*.md", "CITATION.cff", "LICENSE", "licenses/*.txt",
                        "docs/*.md", "docs/catalogue.json", "docs/manual/*.md",
                        "docs/reference/*.md", "docs/assets/manual/*.png", "docs/ai/MODEL_REGISTRY.md", "account.example.json"):
            for source in Path(".").glob(pattern):
                destination = target / source
                self.mkpath(str(destination.parent))
                self.copy_file(str(source), str(destination))


setup(cmdclass={"build_py": BuildWithHelp})
