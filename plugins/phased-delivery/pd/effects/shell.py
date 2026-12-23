"""Read shell commands without executing them."""

import glob
import os
import re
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


class _Lexer:
    def __init__(self, text):
        self.text, self.pos = text, 0
        self.heredocs = []

    def word(self):
        text, pattern, known, quote = [], [], True, ''
        while self.pos < len(self.text):
            c = self.text[self.pos]
            if not quote and (c.isspace() or c in ';|&<>(){}'):
                break
            self.pos += 1
            if c in "'\"" and (not quote or quote == c):
                quote = '' if quote else c
                continue
            if c == '\\' and quote != "'" and self.escape(quote, text, pattern):
                continue
            if c in '$`' and quote != "'":
                known = False
                part = self.expansion(c)
                text.append(part)
                pattern.append(glob.escape(part))
                continue
            text.append(c)
            pattern.append(glob.escape(c) if quote else c)
        return Word(''.join(text), ''.join(pattern) if known else None, known)

    def escape(self, quote, text, pattern):
        if self.pos >= len(self.text):
            return False
        nxt = self.text[self.pos]
        if quote and nxt not in '$`"\\\n':
            return False
        self.pos += 1
        if nxt != '\n':
            text.append(nxt)
            pattern.append(glob.escape(nxt))
        return True

    def expansion(self, c):
        if c == '$' and self.text[self.pos:self.pos + 1] == '(':
            return c + self.substitution()
        if c == '$' and self.text[self.pos:self.pos + 1] == '{':
            end = self.text.find('}', self.pos + 1)
            end = len(self.text) if end < 0 else end + 1
            part = self.text[self.pos:end]
            self.pos = end
            return c + part
        if c == '`':
            start = self.pos
            while self.pos < len(self.text):
                char = self.text[self.pos]
                self.pos += 1
                if char == '`':
                    break
                if char == '\\' and self.pos < len(self.text):
                    self.pos += 1
            return c + self.text[start:self.pos]
        return c

    def substitution(self):
        start, depth, quote = self.pos, 0, ''
        while self.pos < len(self.text):
            c = self.text[self.pos]
            self.pos += 1
            if c == '\\' and quote != "'" and self.pos < len(self.text):
                self.pos += 1
                continue
            if c in "'\"" and (not quote or c == quote):
                quote = '' if quote else c
                continue
            if quote:
                continue
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if not depth:
                    break
        return self.text[start:self.pos]

    def skip_heredocs(self):
        for delimiter, strip in self.heredocs:
            while self.pos < len(self.text):
                end = self.text.find('\n', self.pos)
                end = len(self.text) if end < 0 else end
                line = self.text[self.pos:end]
                self.pos = min(end + 1, len(self.text))
                if (line.lstrip('\t') if strip else line) == delimiter:
                    break
        self.heredocs.clear()

    def tokens(self):
        while self.pos < len(self.text):
            c = self.text[self.pos]
            if c in ' \t\r':
                self.pos += 1
            elif c == '#':
                end = self.text.find('\n', self.pos)
                self.pos = len(self.text) if end < 0 else end
            elif c in ';|&<>(){}\n':
                yield self.operator()
                if c == '\n' and self.heredocs:
                    self.skip_heredocs()
            else:
                yield self.word()

    def operator(self):
        match = re.match(r'<<-|<<|>>|<<|<>|>&|<&|&&|\|\||\|&|[;|&<>(){}\n]', self.text[self.pos:])
        op = match.group()
        self.pos += len(op)
        return op


class _Parser:
    def __init__(self, text, folder):
        self.lex = _Lexer(text)
        self.folder = folder
        self.stack = []
        self.before = ''
        self.words, self.reads, self.writes = [], [], []
        self.target = ''
        self.result = []

    def finish(self):
        if not (self.words or self.reads or self.writes):
            return
        words = self.words
        if len(words) > 2 and os.path.basename(words[0].text) in ('python', 'python2', 'python3') and words[1].text == '-c':
            words[2] = Word(words[2].text, None, False)
        before = self.before if self.result else ''
        command = Command(words, self.reads, self.writes, before, self.folder)
        self.add(command)
        self.words, self.reads, self.writes = [], [], []
        self.target = ''

    def add(self, command):
        words = command.words
        if len(words) > 2 and os.path.basename(words[0].text) in ('sh', 'bash', 'dash', 'ksh', 'zsh') and words[1].text in ('-c', '-lc') and words[2].known:
            inner = parse_commands(words[2].text, command.folder)
            if inner:
                inner[0] = inner[0]._replace(before=command.before, reads=command.reads + inner[0].reads,
                                           writes=command.writes + inner[0].writes)
                self.result.extend(inner)
            return
        self.result.append(command)
        if words and words[0].text == 'cd':
            self.move(words)

    def move(self, words):
        pattern = words[1].glob if len(words) == 2 else None
        literal = (pattern or '').replace('[[]', '').replace('[*]', '').replace('[?]', '')
        if len(words) != 2 or not words[1].known or glob.has_magic(literal) or self.folder is None:
            self.folder = None
        else:
            self.folder = os.path.normpath(os.path.join(self.folder, words[1].text))

    def operand(self, word):
        if not self.target:
            self.words.append(word)
        elif self.target in ('<<', '<<-'):
            self.lex.heredocs.append((word.text, self.target == '<<-'))
        elif self.target not in ('>&', '<&', '<<<'):
            (self.reads if self.target.startswith('<') else self.writes).append(word)
        self.target = ''

    def operator(self, op):
        if op in ('<', '>', '>>', '<<', '<<-', '<<<', '<>', '>&', '<&'):
            adjacent = self.lex.pos - len(op) > 0 and self.lex.text[self.lex.pos - len(op) - 1].isdigit()
            if adjacent and self.words and self.words[-1].text.isdigit():
                self.words.pop()
            self.target = op
            return
        self.finish()
        if op == '(':
            self.stack.append(self.folder)
        elif op == ')':
            if self.stack:
                self.folder = self.stack.pop()
        elif op not in ('{', '}'):
            self.before = {'|&': '|', '\n': ';'}.get(op, op)


def parse_commands(text: str, folder: str) -> list[Command]:
    parser = _Parser(text, folder)
    for token in parser.lex.tokens():
        if isinstance(token, Word):
            parser.operand(token)
        else:
            parser.operator(token)
    parser.finish()
    return parser.result


def word_paths(word: Word, folder: str) -> list[str]:
    if folder is None:
        return []
    if not word.known:
        fragments = re.findall(r'''(['"])((?:\\.|[^\\\n])*?)\1''', word.text)
        values = [s for _, s in fragments if '/' in s and not any(c in s for c in '\\$`{}')]
        return [os.path.abspath(os.path.join(folder, value)) for value in values]
    value = word.text.split('=', 1)[1] if word.text.startswith('-') and '=' in word.text else word.text
    if not value:
        return []
    pattern = word.glob or value
    if word.text.startswith('-') and '=' in word.text:
        pattern = pattern.split('=', 1)[1]
    path = os.path.abspath(os.path.join(folder, value))
    matches = glob.glob(os.path.join(folder, pattern))
    return [os.path.abspath(p) for p in matches] or [path]
