"""The writer report check names a reported test id that is no new test."""

from pd.rules.phase_tests import writer_problems


def test_report_naming_a_test_by_another_path_is_told_the_expected_id():
    report = {"tests": [{"test": "tests/test_a.py::test_x", "outcomes": ["O1"], "parts": [{"asserts": ["assert x"]}]}]}
    problems = writer_problems(report, ["O1"], {"pkg/tests/test_a.py::test_x": ["assert x"]}, 3)
    assert problems[0] == ("no new test is named tests/test_a.py::test_x; "
                           "name each test as one of: pkg/tests/test_a.py::test_x")
