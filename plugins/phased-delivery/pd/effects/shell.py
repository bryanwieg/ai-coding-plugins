"""Interfaces for reading shell commands without executing them."""

from typing import Literal, NamedTuple


class Word(NamedTuple):
    text: str
    glob: str | None
    known: bool


class Command(NamedTuple):
    words: list[Word]
    reads: list[Word]
    writes: list[Word]
    before: Literal["", ";", "&&", "||", "|", "&"]
    folder: str | None


def parse_commands(text: str, folder: str) -> list[Command]:
    raise NotImplementedError


def word_paths(word: Word, folder: str) -> list[str]:
    raise NotImplementedError
