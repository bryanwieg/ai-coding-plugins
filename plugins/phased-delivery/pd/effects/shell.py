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
        text, pattern, known, quote, braces = [], [], True, '', False
        while self.pos < len(self.text):
            c = self.text[self.pos]
            if not quote and c in ' \t\r\n;|&<>()':
                break
            self.pos += 1
            if c == '$' and not quote and self.text[self.pos:self.pos + 1] in ("'", '"'):
                quote = "A" if self.text[self.pos] == "'" else '"'
                self.pos += 1
                continue
            if (c == "'" and quote == "A") or (c in "'\"" and (not quote or quote == c)):
                quote = '' if quote else c
                continue
            if c == '\\' and quote == 'A':
                known = self.ansi_escape(text, pattern) and known
                continue
            if c == '\\' and quote != "'" and self.escape(quote, text, pattern):
                continue
            if c in '$`' and quote not in ("'", "A"):
                known = False
                part = self.expansion(c)
                text.append(part)
                pattern.append(glob.escape(part))
                continue
            braces = braces or (not quote and c == '{')
            text.append(c)
            pattern.append({'~': '[~]'}.get(c, glob.escape(c)) if quote else c)
        value = ''.join(text)
        if re.search(r'\{[^{}]*[,\.][^{}]*\}', value) and braces:
            known = False
        return Word(value, ''.join(pattern).replace('[^', '[!') if known else None, known)

    def ansi_escape(self, text, pattern):
        if self.pos >= len(self.text):
            text.append('\\')
            pattern.append('\\')
            return False
        c = self.text[self.pos]
        self.pos += 1
        text.append(c if c in "'\\" else '\\' + c)
        pattern.append(glob.escape(text[-1]))
        return c in "'\\"

    def escape(self, quote, text, pattern):
        if self.pos >= len(self.text):
            return False
        nxt = self.text[self.pos]
        if quote and nxt not in '$`"\\\n':
            return False
        self.pos += 1
        if nxt != '\n':
            text.append(nxt)
            pattern.append('[~]' if nxt == '~' else glob.escape(nxt))
        return True

    def expansion(self, c):
        if c == '$' and self.text[self.pos:self.pos + 1] == '(':
            return c + self.substitution()
        if c == '$' and self.text[self.pos:self.pos + 1] == '{':
            return c + self.parameter()
        if c == '`':
            return c + self.backquote()
        return c

    def backquote(self):
        start = self.pos
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == '`':
                break
            if char == '\\' and self.pos < len(self.text):
                self.pos += 1
        return self.text[start:self.pos]

    def parameter(self):
        start, depth, quote = self.pos, 0, ''
        while self.pos < len(self.text):
            c = self.text[self.pos]
            self.pos += 1
            if c == '\\' and quote != "'":
                self.pos += self.pos < len(self.text)
            elif c == '$' and quote != "'" and self.text[self.pos:self.pos + 1] in ('(', '{'):
                self.expansion(c)
            elif c in "'\"" and (not quote or quote == c):
                quote = '' if quote else c
            elif not quote and c == '{':
                depth += 1
            elif not quote and c == '}':
                depth -= 1
                if not depth:
                    break
        return self.text[start:self.pos]

    def substitution(self):
        start, depth, target = self.pos, 0, ''
        nested = _Lexer(self.text)
        nested.pos = start
        for token in nested.tokens():
            if isinstance(token, Word):
                if target:
                    nested.heredocs.append((token.text, target == '<<-'))
                target = ''
            elif token in ('<<', '<<-'):
                target = token
            elif token == '(':
                depth += 1
            elif token == ')':
                depth -= 1
                if not depth:
                    break
        self.pos = nested.pos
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
            if self.text[self.pos:self.pos + 2] == '\\\n':
                self.pos += 2
            elif c in ' \t\r':
                self.pos += 1
            elif c == '#':
                end = self.text.find('\n', self.pos)
                self.pos = len(self.text) if end < 0 else end
            elif c in ';|&<>()\n' or (c in '{}' and (self.pos + 1 == len(self.text) or self.text[self.pos + 1] in ' \t\r\n;|&<>()')):
                yield self.operator()
                if c == '\n' and self.heredocs:
                    self.skip_heredocs()
            else:
                yield self.word()

    def operator(self):
        match = re.match(r'<<<|<<-|&>>|&>|>\||>>|<<|<>|>&|<&|&&|\|\||\|&|[;|&<>(){}\n]', self.text[self.pos:])
        op = match.group()
        self.pos += len(op)
        return op


def executable_index(words: list[Word]) -> int:
    """Where the program's name stands, after shell keywords and assignments; len(words) without one."""
    index = 0
    while index < len(words):
        text = words[index].text
        if text not in ('if', 'then', 'elif', 'else', 'while', 'until', 'do', '!') and not re.match(r'^[A-Za-z_][A-Za-z_0-9]*=', text):
            break
        index += 1
    return index


def shell_script_index(words: list[str]) -> int | None:
    if not words or os.path.basename(words[0]) not in ('sh', 'bash', 'dash', 'ksh', 'zsh'):
        return None
    if len(words) > 2 and words[1] in ('-c', '-lc'):
        return 2
    if len(words) > 3 and words[1:3] == ['-l', '-c']:
        return 3
    return None


class _Parser:
    def __init__(self, text, folder):
        self.lex = _Lexer(text)
        self.folder = folder
        self.list_folder = folder
        self.stack = []
        self.brace_list_folders = []
        self.before = ''
        # `before` still reports a pipe into a group on the group's first command.
        self.piped = False
        self.words, self.reads, self.writes = [], [], []
        self.target = ''
        self.result = []

    def finish(self, after=''):
        self.target = ''
        if not (self.words or self.reads or self.writes):
            return
        words = self.words
        index = executable_index(words)
        run = words[index:]
        if len(run) > 2 and os.path.basename(run[0].text) in ('python', 'python2', 'python3') and run[1].text == '-c':
            words[index + 2] = Word(run[2].text, None, False)
        before = self.before if self.result else ''
        command = Command(words, self.reads, self.writes, before, self.folder)
        self.add(command, after)
        self.words, self.reads, self.writes = [], [], []

    def add(self, command, after):
        index = executable_index(command.words)
        words = command.words[index:]
        script = shell_script_index([w.text for w in words])
        if script is not None and words[script].known:
            inner = parse_commands(words[script].text, command.folder)
            if inner:
                # $0, $1... are kept for their paths, unknown as words: whether the script uses them is not told
                positional = [w._replace(known=False) for w in words[script + 1:]]
                inner[0] = inner[0]._replace(words=command.words[:index] + inner[0].words + positional, before=command.before, reads=command.reads + inner[0].reads,
                                           writes=command.writes + inner[0].writes)
                self.result.extend(inner)
                return
            if script == 3:
                normalized = command.words[:index + 1] + [Word('-lc', '-lc', True)] + words[script:]
                command = command._replace(words=normalized)
        self.result.append(command)
        if words and words[0].text == 'cd' and not self.piped and after not in ('|', '|&'):
            self.move(words)

    def move(self, words):
        pattern = words[1].glob if len(words) == 2 else None
        literal = (pattern or '').replace('[[]', '').replace('[*]', '').replace('[?]', '').replace('[~]', '_')
        if len(words) != 2 or not words[1].known or words[1].text == '-' or literal.startswith('~') or glob.has_magic(literal) or (self.folder is None and not os.path.isabs(words[1].text)):
            self.folder = None
        else:
            self.folder = os.path.normpath(os.path.join(self.folder or '', words[1].text))

    def operand(self, word):
        if not self.target:
            self.words.append(word)
        elif self.target in ('<<', '<<-'):
            self.lex.heredocs.append((word.text, self.target == '<<-'))
        elif self.target != '<<<' and not (self.target in ('>&', '<&') and (word.text.isdigit() or word.text == '-')):
            (self.reads if self.target.startswith('<') else self.writes).append(word)
        self.target = ''

    def operator(self, op):
        if op in ('<', '>', '>>', '<<', '<<-', '<<<', '<>', '>&', '<&', '>|', '&>', '&>>'):
            adjacent = self.lex.pos - len(op) > 0 and self.lex.text[self.lex.pos - len(op) - 1].isdigit()
            if adjacent and self.words and self.words[-1].text.isdigit():
                self.words.pop()
            self.target = op
            return
        ended = bool(self.words or self.reads or self.writes)
        if op in ('{', '}') and self.words:
            self.operand(Word(op, op, True))
            return
        self.finish(op)
        if op == '\n' and not ended and self.before != ';':
            return
        self.separate(op)

    def separate(self, op):
        self.piped = op in ('|', '|&')
        if op == '(':
            self.stack.append((self.folder, self.list_folder))
            self.list_folder = self.folder
        elif op == ')':
            self.before = ';'
            if self.stack:
                self.folder, self.list_folder = self.stack.pop()
        elif op == '{':
            self.brace_list_folders.append(self.list_folder)
            self.list_folder = self.folder
        elif op == '}':
            if self.brace_list_folders:
                self.before = ';'
                self.list_folder = self.brace_list_folders.pop()
        else:
            self.before = {'|&': '|', '\n': ';'}.get(op, op)
            if op == '&':
                self.folder = self.list_folder
            if self.before in (';', '&'):
                self.list_folder = self.folder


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
    if word.glob is None:
        return _unsettled_paths(word.text, folder)
    if '=' in word.text and not word.text.startswith('-'):
        left, right = word.text.split('=', 1)
        if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', left) and right:
            pattern = (word.glob or word.text).split('=', 1)[1]
            extra = word_paths(Word(right, pattern, True), folder)
            whole = glob.glob(os.path.join(glob.escape(folder), word.glob or word.text))
            return list(dict.fromkeys(extra + [os.path.abspath(p) for p in (whole or [os.path.join(folder, word.text)])]))
    value = word.text.split('=', 1)[1] if word.text.startswith('-') and '=' in word.text else word.text
    if not value:
        return []
    pattern = word.glob or value
    if word.text.startswith('-') and '=' in word.text:
        pattern = pattern.split('=', 1)[1]
    path = os.path.abspath(os.path.join(folder, value))
    matches = glob.glob(os.path.join(glob.escape(folder), pattern))
    return [os.path.abspath(p) for p in matches] or [path]


def _unsettled_paths(text, folder):
    fragments = re.findall(r'''(['"])((?:\\.|[^\\\n])*?)\1''', text)
    values = [s for _, s in fragments if '/' in s and not re.search(r'[\\$`{}]', s)]
    brace = re.match(r'^([^$`{}]*?/)(?=\{[^{}]*[,\.])', text)
    if brace:
        values.append(brace.group(1))
    return [os.path.abspath(os.path.join(folder, value)) for value in values]
