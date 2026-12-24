import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "check-text.py"


def check_text(git, *args):
    """The exit code of check-text.py and the place each line it prints names."""
    done = subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", git.top], capture_output=True, text=True, check=False)
    return done.returncode, [line.split(": ")[0] for line in done.stdout.splitlines()]


def write(git, name, text):
    path = Path(git.top, name)
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)


def test_documents_reports_each_fault_of_a_folder(repo):
    write(repo, "docs_ai/index.md", "[long](long.md)\n[gone](gone.md)\n[full](full.md)\n" + "text\n" * 48)
    write(repo, "docs_ai/long.md", "text\n" * 151)
    write(repo, "docs_ai/full.md", "text\n" * 150)
    write(repo, "docs_ai/unlisted.md", "text\n")

    assert check_text(repo, "documents") == (
        1, ["docs_ai/index.md:1", "docs_ai/index.md:2", "docs_ai/long.md:1", "docs_ai/unlisted.md:1"])


def test_comments_reports_overlong_ones_of_tracked_or_changed_files(repo):
    write(repo, "old.py", "# one\n# two\n# three\ndef old():\n    pass\n")
    write(repo, "even.py", "# one\n# two\ndef even():\n    pass\n")
    write(repo, "tool.sh", "echo\n")
    repo.commit(["old.py", "even.py", "tool.sh"], "add")

    assert check_text(repo, "comments") == (1, ["old.py:1", "tool.sh"])
    assert check_text(repo, "comments", "--base", "HEAD") == (0, [])

    write(repo, "new.py", "# one\n# two\n# three\ndef new():\n    pass\n")

    assert check_text(repo, "comments", "--base", "HEAD") == (1, ["new.py:1"])
