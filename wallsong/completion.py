"""Shell completion scripts, made from the same parser the command line uses.

`wallsong completion fish|bash|zsh` prints one. Commands, their options and the help
topics come from the parser and helptext.py, so a new option completes without
editing anything here. Wallpaper and music arguments complete as files, folder
options as folders.
"""
from . import helptext

SHELLS = ("bash", "fish", "zsh")
FILE_ARGS = {"paper", "video", "music"}      # positionals that are paths
DIR_OPTS = {"--backup", "--wallpapers", "--music"}
GLOBAL_OPTS = [("--wallpapers", "wallpapers folder"), ("--music", "music folder"), ("--version", "print the version")]


def _spec(parsers):
    """[(name, summary, [(option, takes_value, help)], positional kind)] in help order.

    The positional kind is "files", "words:<w1 w2 ...>" or "".
    """
    out = []
    for name, c in helptext.COMMANDS.items():
        p = parsers[name]
        opts, kind = [], ""
        for act in p._actions:
            if act.option_strings:
                opt = max(act.option_strings, key=len)
                if opt != "--help":
                    opts.append((opt, act.nargs != 0, act.help or ""))
            elif act.dest in FILE_ARGS:
                kind = "files"
            elif act.dest == "topic":
                kind = "words:" + " ".join([*helptext.COMMANDS, *helptext.TOPICS])
            elif act.choices:
                kind = "words:" + " ".join(act.choices)
        out.append((name, c["summary"], opts, kind))
    return out


def script(shell, parsers):
    return {"bash": _bash, "fish": _fish, "zsh": _zsh}[shell](_spec(parsers))


# ------------------------------------------------------------------ fish
def _fq(text):
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _fish(spec):
    names = " ".join(n for n, *_ in spec)
    lines = ["# wallsong completions for fish (from `wallsong completion fish`)",
             "complete -c wallsong -f",
             f"set -l __wallsong_cmds {names}",
             "set -l __wallsong_top \"not __fish_seen_subcommand_from $__wallsong_cmds\""]
    for opt, desc in GLOBAL_OPTS:
        value = " -x -a '(__fish_complete_directories)'" if opt in DIR_OPTS else ""
        lines.append(f"complete -c wallsong -n \"$__wallsong_top\" -l {opt[2:]}{value} -d {_fq(desc)}")
    for name, summary, opts, kind in spec:
        lines.append(f"complete -c wallsong -n \"$__wallsong_top\" -a {name} -d {_fq(summary)}")
    for name, summary, opts, kind in spec:
        when = f"-n '__fish_seen_subcommand_from {name}'"
        if kind == "files":
            lines.append(f"complete -c wallsong {when} -F")
        elif kind.startswith("words:"):
            lines.append(f"complete -c wallsong {when} -a {_fq(kind[6:])}")
        for opt, takes, desc in opts:
            value = (" -x -a '(__fish_complete_directories)'" if opt in DIR_OPTS
                     else " -x" if takes else "")
            lines.append(f"complete -c wallsong {when} -l {opt[2:]}{value} -d {_fq(desc)}")
    return "\n".join(lines)


# ------------------------------------------------------------------ bash
def _bash(spec):
    names = " ".join(n for n, *_ in spec)
    cases = []
    for name, summary, opts, kind in spec:
        words = kind[6:] if kind.startswith("words:") else ""
        files = "" if kind == "files" else " nofiles=1;"
        cases.append(f"        {name}) opts=\"{' '.join(o for o, *_ in opts)}\"; words=\"{words}\";{files};")
    value_opts = sorted({o for _, _, opts, _ in spec for o, takes, _ in opts if takes} | {"--wallpapers", "--music"})
    dir_opts = "|".join(sorted(DIR_OPTS))
    other_value_opts = "|".join(o for o in value_opts if o not in DIR_OPTS)
    return f"""# wallsong completions for bash (from `wallsong completion bash`)
_wallsong() {{
    local cur=${{COMP_WORDS[COMP_CWORD]}} prev=${{COMP_WORDS[COMP_CWORD-1]}} cmd="" i opts="" words="" nofiles=""
    for ((i = 1; i < COMP_CWORD; i++)); do
        case ${{COMP_WORDS[i]}} in
            --wallpapers|--music) ((i++)) ;;
            -*) ;;
            *) cmd=${{COMP_WORDS[i]}}; break ;;
        esac
    done
    case $prev in
        {dir_opts}) COMPREPLY=($(compgen -d -- "$cur")); return ;;
        {other_value_opts}) compopt +o default +o bashdefault 2>/dev/null; return ;;   # a number or a name
    esac
    if [[ -z $cmd ]]; then
        if [[ $cur == -* ]]; then
            COMPREPLY=($(compgen -W "--wallpapers --music --version" -- "$cur"))
        else
            COMPREPLY=($(compgen -W "{names}" -- "$cur"))
        fi
        return
    fi
    case $cmd in
{chr(10).join(cases)}
    esac
    if [[ $cur == -* ]]; then
        COMPREPLY=($(compgen -W "$opts" -- "$cur"))
    elif [[ -n $words ]]; then
        COMPREPLY=($(compgen -W "$words" -- "$cur"))
    elif [[ -n $nofiles ]]; then
        compopt +o default +o bashdefault 2>/dev/null
    fi
    # anything else: bash's own file completion (-o default), which handles spaces
}}
complete -o bashdefault -o default -F _wallsong wallsong"""


# ------------------------------------------------------------------ zsh
def _zq(text):
    """Text inside a zsh _arguments '[...]' or a _describe 'name:text' entry."""
    return text.replace("\\", "\\\\").replace("'", "'\\''").replace(":", "\\:").replace("[", "\\[").replace("]", "\\]")


def _zsh(spec):
    cmds = "\n".join(f"        '{n}:{_zq(s)}'" for n, s, *_ in spec)
    cases = []
    for name, summary, opts, kind in spec:
        args = []
        for opt, takes, desc in opts:
            value = (":folder:_directories" if opt in DIR_OPTS else ":value: " if takes else "")
            args.append(f"'{opt}[{_zq(desc)}]{value}'")
        if kind == "files":
            args.append("'*:file:_files'")
        elif kind.startswith("words:"):
            args.append(f"'1:word:({kind[6:]})'")
        cases.append(f"            {name}) _arguments {' '.join(args)} ;;" if args else f"            {name}) ;;")
    return f"""#compdef wallsong
# wallsong completions for zsh (from `wallsong completion zsh`)
_wallsong() {{
    local -a cmds
    cmds=(
{cmds}
    )
    local curcontext=$curcontext state line
    _arguments -C \\
        '--wallpapers[wallpapers folder]:folder:_directories' \\
        '--music[music folder]:folder:_directories' \\
        '--version[print the version]' \\
        '1:command:->cmd' '*::arg:->args'
    case $state in
        cmd) _describe command cmds ;;
        args)
            case $words[1] in
{chr(10).join(cases)}
            esac ;;
    esac
}}
if [[ $funcstack[1] == _wallsong ]]; then _wallsong "$@"; else compdef _wallsong wallsong; fi"""
