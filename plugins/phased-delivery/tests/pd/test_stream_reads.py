"""What a stream's completed tool uses count as read: the files opened and the lines shown beyond the excerpts."""
import json

import pytest

from pd.effects.stream_reads import measures, opened_files

FILES = {"x": "abc\ndef\n", "[x]": "q\n", "a b": "abc\ndef\n", "é": "é\né\n", "empty": ""}
NUMBERED = "     1\tabc\n     2\tdef\n"
# tool input, its result: (output, is_error), "other" for another use's id or None for none; then the files opened and
# the lines shown beyond no excerpt and beyond x:1-1
USES = [
    ("cat x", ("abc\ndef\n", False), ["x"], 2, 1),
    ({"file_path": "x"}, ("1\tabc\n2\tdef\n", False), ["x"], 2, 1),
    ("cat x", ("cat: x: Permission denied", True), [], 0, 0),
    ({"file_path": "x"}, ("denied", True), [], 0, 0),
    ("cat x", None, [], 0, 0),
    ("cat x", "other", [], 0, 0),
    ("wc x", ("2 2 8 x\n", False), [], 0, 0),
    ("echo x", ("x\n", False), [], 0, 0),
    ("false && cat x", ("", False), [], 0, 0),
    ("cat [x]", ("abc\ndef\n", False), ["x"], 2, 1),
    ("cat '[x]'", ("q\n", False), ["[x]"], 1, 1),
    ("cat 'a b'", ("abc\ndef\n", False), ["a b"], 2, 2),
    ("nl -ba x | sed -n '1,80p'", (NUMBERED, False), ["x"], 2, 1),
    ("rg abc x", ("abc\n", False), ["x"], 0, 0),
    ("head -c 2 x", ("ab", False), ["x"], 1, 0),
    ("head -c 5 x", ("abc\nd", False), ["x"], 2, 1),
    ("tail -c 2 x", ("f\n", False), ["x"], 1, 1),
    ("head -c 3 é", ("é\n", False), ["é"], 1, 1),
    ("cat empty", ("", False), ["empty"], 0, 0),
    ("head -c 2 empty", ("", False), ["empty"], 0, 0),
]


def events(given, result):
    """The stream lines of one Bash command or Read input and, unless result is None, a tool_result."""
    name, args = ("Bash", {"command": given}) if isinstance(given, str) else ("Read", given)
    found = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": args}]}}]
    if result:
        key, (output, failed) = ("t2", ("", False)) if result == "other" else ("t1", result)
        done = {"type": "tool_result", "tool_use_id": key, "content": output, "is_error": failed}
        found.append({"type": "user", "message": {"content": [done]}})
    return "".join(json.dumps(e) + "\n" for e in found)


@pytest.mark.parametrize("given, result, opened, beyond, excerpted", [
    *USES,
    ("pytest x", None, [], 0, 0),  # a test run counts without its completion
])
def test_completed_reads_count_only_shown_source_lines(tmp_path, given, result, opened, beyond, excerpted):
    top, out = tmp_path / "repo", tmp_path / "call"
    top.mkdir()
    out.mkdir()
    for name, text in FILES.items():
        (top / name).write_text(text)
    (out / "stream.jsonl").write_text(events(given, result))
    tests = int(str(given).startswith("pytest"))
    assert opened_files(str(top), str(out / "stream.jsonl")) == opened
    for inputs, lines in (("", beyond), ("### x:1-1\n", excerpted)):
        (out / "inputs.md").write_text(inputs)
        assert measures(str(top), str(out)) == {"beyond_pack": lines, "test_runs": tests}
