# Planning each stage kind

A work phase is built in levels, and each stage's `kind` names its level:
`skeleton`, `interfaces`, `internals` or `integration`, or a run of adjacent
levels joined by `+` when one stage covers them (`skeleton+interfaces`).
Each level settles different decisions, reads different code and rests on
different assumptions. Name the stage's assumptions in its phase's file,
check them against the code, and record what could not be checked yet (see
Assumptions and Notes in [phase-file-template.md](phase-file-template.md)).
A merged stage follows the part for each of its levels.

**Skeleton.**
- Settle: where every new file lives, how it is named, how it is registered
  or wired (entry points, routes, configuration, build and package files), and
  how it stays inactive until integration (flag, unregistered, unreachable).
- Read: the project's layout and conventions, the registration and build
  files the new pieces join, and neighbors of the same kind to copy their
  pattern.
- Assumptions to check: where things belong, that the wiring point exists
  and works as believed, that inactive code really has no effect.
- Done when: the files exist and are wired, the project builds and its
  existing tests pass, behavior is unchanged, and the test harness can drive
  the real entry point the outcome tests will use.

**Interfaces.**
- Settle every contract of the phase here: signatures, inputs and outputs,
  data formats, error cases at trust boundaries, and which component owns
  what. Later stages, and phases that depend on this one, consume these
  contracts; they do not invent new ones.
- Read: every existing interface the new code calls or is called by, the real
  data formats it reads or writes, and existing types it should reuse.
- Assumptions to check: what existing callers and callees actually accept and
  return, how data really looks (sample it where possible), that the
  responsibility split covers every requirement once.
- Done when: the phase's flow traces end to end through mock bodies
  returning fixed or pass-through data, the contracts are written in the
  code itself, not only in the plan, and every outcome test is written and
  runs through the mocks, marked expected-fail where the mocks cannot
  produce the outcome yet.

**Opening stage.** A work phase with two or more stages of kind internals
opens with one stage of kind `skeleton+interfaces` that covers the whole
phase, not one area of it. Its brief has a fixed shape:
- Settle: the scaffold signature of every contract the phase builds that a
  later stage uses. These signatures are fixed here; later stages consume them.
- Read: what the skeleton and interfaces parts above read, and the phase's
  outcome tests.
- Assumptions to check: those of the skeleton and interfaces parts above.
- Done when: the project builds and its existing tests pass, the phase's entry
  point runs end to end through its mock bodies, returning fixed or
  pass-through data, and every outcome test of the phase is written and runs,
  marked expected-fail where the mocks cannot produce the outcome yet.

The stage is never merged with internals: its mock bodies are what the
internals stages replace, one area at a time, so a stage that also builds
logic would hide them.

**Internals.** The real logic for one area or file, grouped so that a stage
changes about 100-300 lines; a phase may have several. Split an area into more
than one stage only when its parts touch no common file or contract, or need a
different model.
- Settle: the behavior behind the contracts the stage provides or uses: the
  algorithm or approach for each, the existing code it reuses, edge cases it
  handles, which outcome tests it makes pass, and any other test it needs under
  [test-planning.md](test-planning.md).
- Read: the contracts and mocks it replaces, the code it calls, existing
  helpers that already do part of the job, and the tests of that code.
- Assumptions to check: that the contracts cover everything the real logic
  needs, that existing helpers behave as their names suggest, performance or
  data size limits that matter.
- Done when: the mock bodies it replaces are gone, the outcome tests it names
  have their expected-fail marks removed and pass, its other tests pass, and
  the contracts are unchanged. If the real logic needs a different contract,
  that is a revision of the stage that provides it, not a local change.

**Integration.**
- Settle: how the new work is switched on, what old code, configuration and
  data it replaces and how those are retired or migrated, the order of
  switching so nothing is left half-working, and how to undo it if required.
  Documentation is the docs phase's.
- Read: every caller of what is being replaced, configuration and deployment
  files, and existing migrations.
- Assumptions to check: that every user of the old path is found, that data
  written by older versions is handled, that nothing outside the repository
  depends on what is removed.
- Done when: the new path is the only path, the old one is gone or
  deliberately kept with a reason, every outcome test of the phase passes
  with no expected-fail mark left, the phase suite (`build.json`'s
  `suite`, run by the driver at the phase end, not a stage check) passes
  within its time budget.

**Docs.** Every plan ends with exactly one docs phase, phase kind `docs`,
after all the work is built; it depends on every work phase, and its stages
have kind `docs`, never joined with another level.
- Settle: which documentation files describe the changed behavior, and per
  file what is updated or removed as stale. Documentation files are READMEs,
  changelogs and docs pages; prompt and skill files that are the product
  are work, not docs.
- Read: the built code as it now is, and every documentation file that
  names what changed.
- Assumptions to check: that the code is final, so the text describes what
  was built rather than what was planned; that no other documentation file
  names what changed.
- Done when: those documentation files match the built code, with no stale
  text left.
