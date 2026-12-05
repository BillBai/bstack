"""List the git invocations in a shell command, for pre-shell guards.

Reads the command on stdin. Prints one line per git invocation: the directory it runs in,
a tab, then the git subcommand and its arguments separated by spaces. The directory comes
from `git -C <dir>`, else from the last `cd <dir>` earlier in the command, else ".".

Only a command segment whose first word is `git` (after `VAR=value` prefixes) counts, so
git text inside `echo`, a quoted message, or a heredoc body is not an invocation.
Segments end at `;`, `&&`, `||`, `|`, `&`, and newlines outside quotes. A redirection
outside quotes, such as `2>&1` or `> log`, is not a word of its segment. Global options
before the subcommand, such as `-C <dir>` and `-c key=value`, are consumed.
"""

import re
import shlex
import sys

GLOBALS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}

# Match `<<WORD` or `<<-WORD`, not `<<<` here-strings.
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(\S+)")


def drop_heredoc_bodies(text):
    """Remove the body lines of each `<<WORD` heredoc, keeping the line that opens it."""
    kept, end = [], None
    for line in text.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        kept.append(line)
        opened = HEREDOC.search(line)
        if opened:
            end = opened.group(1).strip("'\"")
    return "\n".join(kept)


def segments(text):
    """Split the command into word lists at shell control operators and newlines."""
    lexer = shlex.shlex(text.replace("\\\n", ""), posix=True, punctuation_chars=";&|<>\n")
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = text.replace("\n", " ; ").split()
    result, current = [], []
    redirection_target = False
    for token in tokens:
        if set(token) <= set(";&|\n"):
            if current:
                result.append(current)
            current = []
            redirection_target = False
        elif set(token) <= set(";&|<>\n"):
            if current and current[-1].isdigit():
                current.pop()
            redirection_target = True
        elif redirection_target:
            redirection_target = False
        else:
            current.append(token)
    if current:
        result.append(current)
    return result


def invocations(text):
    cwd = "."
    for words in segments(drop_heredoc_bodies(text)):
        while words and "=" in words[0] and not words[0].startswith("-"):
            words = words[1:]
        if not words:
            continue
        if words[0] == "cd" and len(words) > 1:
            cwd = words[1]
            continue
        if words[0].rsplit("/", 1)[-1] != "git":
            continue
        run_dir, i = cwd, 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] == "-C" and i + 1 < len(words):
                run_dir = words[i + 1]
            if words[i] in GLOBALS_WITH_VALUE:
                i += 1
            i += 1
        if i < len(words):
            yield run_dir, words[i:]


if __name__ == "__main__":
    for run_dir, args in invocations(sys.stdin.read()):
        print(run_dir + "\t" + " ".join(args))
