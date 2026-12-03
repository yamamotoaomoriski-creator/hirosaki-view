import re

_FM_LINE = re.compile(r'^(?:[A-Za-z_][\w-]*:.*|\s+.*|-\s.*|\s*)$')

def split_front_matter(text):
    """(front matter行, 本文, 状態) 状態は ok / none / unclosed"""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text, "none"
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return lines[1:i], "\n".join(lines[i+1:]), "ok"
        if not _FM_LINE.match(lines[i]):
            return None, text, "unclosed"
    return None, text, "unclosed"
