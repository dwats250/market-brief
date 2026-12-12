"""The private native-publication tree (MI-INTEGRATION-01).

The Reference Library, the Amon Hen experiments folder (its letters, hand list, release holds, desk and publication
flags and their tools) and the editorial masthead are rights-held. They live in the private tree only and never in the
public repository. Tests that read them are marked `private_tree`: they run wherever the tree is present and skip,
named in the session summary, where it is not (a public checkout, hosted CI)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATHS = ("library", "experiments/amon-hen", "templates/amon-editorial.json", "tests/test_amon_hen.py",
         "tests/test_amon_brief_04.py")
PRESENT = all((ROOT / path).exists() for path in PATHS)
# Modules that read the tree as they are imported, so they cannot be collected without it.
MODULES = ("test_ah_autopublication_01.py", "test_amon_brief_02.py", "test_amon_brief_06.py")
