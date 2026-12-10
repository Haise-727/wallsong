#!/usr/bin/env python3
"""Rewrite the generated part of README.md from wallsong/helptext.py.

The README's command and topic sections sit between two markers and come from the
same text as `wallsong help`, so they cannot drift apart. Run after editing help:

    python3 tools/readme.py          # rewrite README.md
    python3 tools/readme.py --check  # exit 1 if README.md is out of date (the tests do this)
"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from wallsong import helptext  # noqa: E402

README = os.path.join(HERE, "README.md")
BEGIN = "<!-- generated from wallsong/helptext.py by tools/readme.py: edit there -->"
END = "<!-- end of generated part -->"


def generated():
    out = [BEGIN, "", "## Commands", ""]
    for name, c in helptext.COMMANDS.items():
        if name == "help":
            continue
        out += [f"### `wallsong {c['synopsis']}`", "", c["summary"][0].upper() + c["summary"][1:] + ".", "",
                "```text", c["description"], "```", "", "```sh", c["examples"], "```", ""]
    out += ["## More", ""]
    for name, (summary, text) in helptext.TOPICS.items():
        out += [f"### {summary[0].upper() + summary[1:]}", "", f"`wallsong help {name}`", "",
                "```text", text, "```", ""]
    out.append(END)
    return "\n".join(out)


def rewrite(text):
    start, end = text.index(BEGIN), text.index(END) + len(END)
    return text[:start] + generated() + text[end:]


def main():
    with open(README, encoding="utf-8") as f:
        text = f.read()
    new = rewrite(text)
    if "--check" in sys.argv:
        sys.exit(0 if new == text else "README.md is out of date: run python3 tools/readme.py")
    with open(README, "w", encoding="utf-8") as f:
        f.write(new)


if __name__ == "__main__":
    main()
