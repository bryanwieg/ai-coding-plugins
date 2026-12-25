"""The layers of pd, lowest first; a module imports only from its own layer or lower ones:
  data      plan, phase, stage, record and review files: load, validate, save
  rules     every decision as a pure function of state (no files, processes or clock)
  measure   the measurer, self-contained; same layer as rules
  effects   adapters for processes, clock, git, model calls and usage, with fakes
  render    Markdown and report text
  services  use cases composing rules over data through effects
  cli       argument parsing and exit codes, one module per command
"""
