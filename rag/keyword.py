import math
import re
from collections import Counter

import numpy as np
import snowballstemmer

STEM = False  # Snowball English stemming in tokenize(): off until it's compared on the eval
STEMMER = snowballstemmer.stemmer("english")  # suffix rules only: "slept" and "owner" stay as they are
QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "‚": "'"})
ELLIPSIS = re.compile(r"…|\.(?:\s*\.){2,}")  # …, ... and . . . .
HYPHEN = re.compile(r"(?<=[^\W\d_])-(?=[^\W\d_])")  # between letters only: to-morrow, not 1914-1918 or a dash
TOKEN = re.compile(r"[^\W_]+")  # letters, accented ones too, and digits
# shortcut: English only, add a Polish list when Polish books are loaded
STOP_WORDS = frozenset("""
a an and are as at be been but by did do does for from had has have he her him his how i if in into is it its
me my of on or s she so t that the their them then there they this to was we were what when where which who whom
why will with would you your
""".split())


def normalize_for_search(text: str) -> str:
    """Lower case, straight quotes, ellipses as spaces, hyphenated words joined, single spaces; accents kept."""
    text = ELLIPSIS.sub(" ", text.lower().translate(QUOTES))
    return " ".join(HYPHEN.sub("", text).split())


def tokenize(text: str) -> list[str]:
    """The words of a normalized text, without stop words, stemmed if STEM is on."""
    tokens = [token for token in TOKEN.findall(normalize_for_search(text)) if token not in STOP_WORDS]
    return STEMMER.stemWords(tokens) if STEM else tokens


class BM25:
    """Okapi BM25 over a fixed list of texts, with IDF = ln(1 + (N - df + 0.5) / (df + 0.5))."""

    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.docs = [Counter(tokenize(text)) for text in texts]
        lengths = np.array([sum(doc.values()) for doc in self.docs], dtype=float)
        avgdl = lengths.mean() if lengths.any() else 1.0  # no text at all: every score is 0 anyway
        self.norm = k1 * (1 - b + b * lengths / avgdl)
        df = Counter(term for doc in self.docs for term in doc)
        self.idf = {term: math.log(1 + (len(texts) - n + 0.5) / (n + 0.5)) for term, n in df.items()}

    def scores(self, query: str) -> np.ndarray:
        """One score per text: the sum over the query's words, 0 where none of them occurs."""
        result = np.zeros(len(self.docs))
        for term in tokenize(query):
            if term in self.idf:
                tf = np.array([doc[term] for doc in self.docs], dtype=float)
                result += self.idf[term] * tf * (self.k1 + 1) / (tf + self.norm)
        return result
