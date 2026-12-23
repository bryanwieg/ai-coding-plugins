"""The one reading of shell commands: words, operators, folders and the paths a word names, with nothing run."""
import os

import pytest

from pd.effects.shell import parse_commands, word_paths


@pytest.fixture
def top(tmp_path):
    (tmp_path / "a/runs").mkdir(parents=True)
    for name in ("x", "y"):
        (tmp_path / "a/runs" / name).write_text("")
    return str(tmp_path)


WORDS = [  # the command text, each command's words
    ("cat a/ru'ns'/\"x\"\\ y", [["cat", "a/runs/x y"]]),
    (r'''echo "a\b" "c\"d" "e\\f" 'g\h' ""''', [["echo", r"a\b", 'c"d', r"e\f", r"g\h", ""]]),
    (r"cat $'a/it\'s' b", [["cat", "a/it's", "b"]]),
    ("bash -lc \"cd a && cat 'runs/x'\"", [["cd", "a"], ["cat", "runs/x"]]),
    ("cat x # cat y", [["cat", "x"]]),
    ("cat <<'EOF' > out\ncat x\nEOF\nls", [["cat"], ["ls"]]),
    ("diff <(cat a) <(cat b)", [["diff"], ["cat", "a"], ["cat", "b"]]),
    ("cat 'open", [["cat", "open"]]),
]


@pytest.mark.parametrize("text, words", WORDS)
def test_words_are_read_as_the_shell_reads_them(top, text, words):
    assert [[w.text for w in c.words] for c in parse_commands(text, top)] == words


@pytest.mark.parametrize("hidden", [
    "x=\"$(cat <<'EOF'\nit's\nEOF\n)\"",
    "x=$(date # it's now\n)",
    'echo "${x:-"}"}"',
    'echo ${x:-"}"}',
    "echo `a \\` b`",
])
def test_a_substitution_does_not_hide_the_commands_after_it(top, hidden):
    assert [w.text for w in parse_commands(f"{hidden}; cat a/runs/x", top)[-1].words] == ["cat", "a/runs/x"]


@pytest.mark.parametrize("text, before", [
    ("a; b && c || d | e & f |& g\nh", ["", ";", "&&", "||", "|", "&", "|", ";"]),
    ("a && (b; c) || d", ["", "&&", ";", "||"]),
    ("a | (b)\nc", ["", "|", ";"]),
    ("a &\nb", ["", "&"]),
    ("a |\nb", ["", "|"]),
])
def test_each_command_keeps_the_operator_before_it(top, text, before):
    assert [c.before for c in parse_commands(text, top)] == before


@pytest.mark.parametrize("text, folder", [
    ("cd a && cd runs && cat x", "a/runs"),
    ("(cd a; cat x); cat y", "."),
    ("{ cd a; cat x; }; cat y", "a"),
    ('cd "$D" && cat x', None),
    ('cd "$D"; cd {top}/a && cat x', "a"),
])
def test_the_last_command_runs_in_the_folder_the_cds_lead_to(top, text, folder):
    want = None if folder is None else os.path.normpath(os.path.join(top, folder))
    assert parse_commands(text.replace("{top}", top), top)[-1].folder == want


@pytest.mark.parametrize("text, known, paths", [
    ("cat a/runs/*", True, ["a/runs/x", "a/runs/y"]),
    ("cat a/'runs'/[^y]", True, ["a/runs/x"]),
    ("cat 'a/runs/*'", True, ["a/runs/*"]),
    ('cat "a/runs/*"', True, ["a/runs/*"]),
    ("cat a/runs/\\*", True, ["a/runs/*"]),
    ("rg --file=a/runs/x", True, ["a/runs/x"]),
    ("cat $F", False, []),
    ("cat \"$(cat 'a/runs/x')\"", False, ["a/runs/x"]),
])
def test_a_word_names_the_paths_it_may_open(top, text, known, paths):
    word = parse_commands(text, top)[0].words[1]
    assert word.known == known
    assert sorted(os.path.relpath(p, top) for p in word_paths(word, top)) == paths


def test_redirections_are_kept_apart_from_the_words(top):
    command = parse_commands("sort < a/runs/x > out 2>&1", top)[0]
    assert [[w.text for w in part] for part in command[:3]] == [["sort"], ["a/runs/x"], ["out"]]


def test_a_python_program_is_one_unknown_word_naming_its_quoted_paths(top):
    word = parse_commands("python3 -c 'open(\"a/runs/x\").read()'", top)[0].words[2]
    assert not word.known
    assert word_paths(word, top) == [os.path.join(top, "a/runs/x")]
