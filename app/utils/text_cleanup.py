import re


# Four or more dots, optionally separated by whitespace, such as the
# leaders in a table of contents: "Scope of Services . . . . . . . 4".
DOT_LEADER_PATTERN = re.compile(r"(?:[ \t]*\.){4,}[ \t]*")


def collapse_dot_leaders(text: str) -> str:
    """
    Replace long runs of dots with a short " ... ".

    Dot leaders carry no meaning, and AI models that copy them
    into their output can get stuck repeating ". . . ." until
    they run out of tokens.
    """

    if not text:
        return text

    return DOT_LEADER_PATTERN.sub(" ... ", text)
