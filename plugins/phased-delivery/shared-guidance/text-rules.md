
## Rules on text

These rules decide which comments, docstrings and documents may be written and which stay. They hold for any
programming language. A project's own rule or layout wins over every rule here.

### Code comes first

Code explains itself by its names, structure and contracts. A comment that is needed to follow the code is a sign
that the code should change: a better name, a type, a split or fewer steps. Every comment has to be maintained.

### Comments and docstrings

A comment or docstring stays only when a reader would get something wrong without it. It then says one of these:

- why the code does something a reader would not expect;
- a limit or an outside fact the code depends on;
- what a caller must know that the name and the types do not show, such as a unit, an error or a side effect.

Every other comment or docstring goes: one that restates the code, tells its history, cites a plan or a ticket, or
repeats a fact given elsewhere. When a needed one also says more than that, only the needed part stays.

A comment or docstring that lists the fields of a value shows that the value should be a type with named fields. The
list belongs in that type.

Two kinds of text are left as they are:

- A comment a tool acts on is code. Examples are a build constraint, an embed directive and a lint exemption.
- A docstring the program prints, such as its help text, is output for its users.

### Every text

- State each fact once, and do not follow a statement with the same fact in other words.
- Text that is wrong gets the smallest correction, in place. Never expand it.
- A passage goes only when what it describes is gone. This holds for documents; the test above decides for comments
  and docstrings.

### Documents for people

Add a document or a passage for people only when a person can do or choose something new that the tool itself does not
tell them, by its help, an error message or its screen, or when the request asks for the document. Write how-to or
reference text, with only the explanation the reader needs to act.

### Agent files

An agent file, such as `AGENTS.md` or `CLAUDE.md`, is loaded in every session, so each line costs tokens every time.
It holds do's, don'ts and other guidance that is no standing rule. A line belongs there only when an agent cannot
find the fact in the code and would get something wrong without it.

A standing rule is a convention of the project. Propose it to the user; never add it.

### Where documents live

- `docs_ai/` at the repository root holds what agents need and the code cannot tell: decisions and their reasons,
  outside limits and known traps. Never how the code works.
- `docs/` holds what users need beyond the README. An agent does not use it as a reference.
- Each of the two folders has an `index.md` of at most 50 lines that links to every document below it. The other files
  are divided by topic, one topic to a file, each of at most 150 lines.

A project that does not use this layout keeps its own; there the layout is only a suggestion.
