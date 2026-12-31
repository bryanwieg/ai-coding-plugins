## Structure findings

A structure finding names a better alternative to the code under review: a change that lowers at least one measured value, raises none past its limit, keeps the behaviour every brief and test names, and keeps these rules on new code:

- a new private function with one caller takes at most 3 parameters (`private_params`), accepts no arbitrary keyword arguments (`private_kwargs`), hands back at most 2 values (`private_returns`), and its name ends in no digit (`numbered_name`); an edit of an existing function may not newly break one of these four rules;
- one comprehension holds one `for` (`comprehension_fors`, `flatten_fors`), and no conditional expression sits inside another (`nested_conditional`).

Its `type` is `structure` and its `kind` one of these:

| Kind | It applies when | Metric |
| --- | --- | --- |
| `limit` | a function's or file's measured value is over its limit | `statements`, `nesting`, `branches`, `params`, `returns`, `file_lines` (a module or class body counts as a function, named `<module>` or the class) |
| `growth` | a change raised a value that was already over its limit | the same metrics |
| `split` | one function or file holds two parts that share no names, and moving one part out lowers a measured value of the source | the source's metric |
| `dense` | one expression holds two or more `for` clauses or a conditional expression inside another | `flatten_fors`, `comprehension_fors` |
| `boundary` | a function reads or writes an outside resource (file, process, network, environment) in a file no brief's contract names for it | the count of such calls |
| `pattern` | the code does a task in a way that differs from the code that already does the same task with the same called names; it cites that code from the same file, else the same directory, else another one | the count of differing call sites |
| `lint` | a configured linter reported an added or changed line | the linter's command word |
| `comment` | a comment or docstring explains how the code works, or lists the fields of a value that should be a type with named fields, and a concrete name, type, split or form with fewer statements, branches or nesting levels makes it unnecessary | `comment_lines`, the lines of the comment or docstring |

A `comment` finding has level `low`, and its `evidence` gives that name, type, split or form. A comment that states a surprising why, a limit, an outside fact or what a caller must know that name and types do not show is no finding, nor is one a tool acts on.

`evidence` names the metric and its value now, the better alternative in one to three sentences, the value it reaches and that no other measured value passes its limit; for `pattern` also the cited code's file and line. `level` is `high` when the value is over 1.5 times its limit, `medium` when over 1.25 times, otherwise `low`, also for a metric with no limit. A `high` finding has severity `blocking`, any other `should-fix`.

A measured finding that counts something the code does not hold is wrong: it is written once with action `mismeasured`, the same file, line and kind, and in `evidence` the line that shows it.
