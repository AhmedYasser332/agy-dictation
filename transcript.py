"""Keep English heard in a mixed utterance without replacing the Arabic draft wholesale."""
from difflib import SequenceMatcher
import re


WORD = re.compile(r"[\w\u064b-\u065f]+(?:[.'/-][\w\u064b-\u065f]+)*(?:\+\+|#)?")
ENGLISH = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:[.'/-][A-Za-z0-9_]+)*(?:\+\+|#)?")
ARABIC = re.compile('[ء-ي]')

# Some proper names never reach the preview in Latin script. Only convert
# whole names, not ambiguous words like كود or parts of longer Arabic words.
NAMES = {
    'بايثون': 'Python', 'جافا سكريبت': 'JavaScript', 'جافاسكريبت': 'JavaScript',
    'تايب سكريبت': 'TypeScript', 'تايبسكريبت': 'TypeScript',
    'جيت هاب': 'GitHub', 'جيتهاب': 'GitHub', 'جيت لاب': 'GitLab',
    'فيجوال ستوديو كود': 'Visual Studio Code', 'فيجوال ستوديو': 'Visual Studio',
    'جوجل كروم': 'Google Chrome', 'جوجل كلاود': 'Google Cloud',
    'أنتي جرافيتي': 'Antigravity', 'انتي جرافيتي': 'Antigravity',
    'تشات جي بي تي': 'ChatGPT', 'شات جي بي تي': 'ChatGPT',
}
NAME_PATTERN = re.compile(r'\b(?:' + '|'.join(map(re.escape, NAMES)) + r')\b')

# Approximate consonants only as a guard against overwriting unrelated Arabic.
SOUNDS = {letter: group[0] for group in (
    'bpبپ', 'tdثتطدضذ', 'gjجغ', 'ckqكقخ', 'fvفڤ', 'szصسشزظ',
    'hهح', 'lل', 'mم', 'nن', 'rر',
) for letter in group}


def _sounds(text):
    return ''.join(SOUNDS[c] for c in text.lower().replace('x', 'ks') if c in SOUNDS)


def _transliteration(english, arabic):
    if not re.fullmatch(r'[ء-ي\u064b-\u065f ]+', arabic):
        return False
    spoken = _sounds(english)
    written = _sounds(arabic)
    return bool(spoken and written) and SequenceMatcher(None, spoken, written).ratio() >= .65


def _keys(words):
    return [word[0].casefold() for word in words]


class MixedTranscript:
    def __init__(self):
        self.mixed = ''
        self.english = []

    def observe(self, text):
        # Finishing up can replace an entire mixed phrase with Arabic spelling.
        if not ARABIC.search(text):
            return
        english = ENGLISH.findall(text)
        if not english:
            return
        if self.english and english[:len(self.english)] != self.english:
            text = self._merge(text)
            english = ENGLISH.findall(text)
        self.mixed = text
        self.english = english

    def restore(self, final):
        return NAME_PATTERN.sub(lambda match: NAMES[match[0]], self._merge(final))

    def _merge(self, final):
        if not self.mixed or self.mixed == final or not ARABIC.search(final):
            return final
        live = list(WORD.finditer(self.mixed))
        words = list(WORD.finditer(final))
        changes = SequenceMatcher(None, _keys(live), _keys(words)).get_opcodes()
        # Work backwards so offsets and punctuation in the exported text stay valid.
        for tag, a, b, i, j in reversed(changes):
            if tag not in ('delete', 'replace') or not a or not i:
                continue
            phrase = self.mixed[live[a].start():live[b - 1].end()]
            if not all(ENGLISH.fullmatch(word) for word in phrase.split()):
                continue
            if tag == 'delete':
                pos = words[i - 1].end()
                final = final[:pos] + ' ' + phrase + final[pos:]
            elif j - i <= b - a + 1:
                start, end = words[i].start(), words[j - 1].end()
                if _transliteration(phrase, final[start:end]):
                    final = final[:start] + phrase + final[end:]
        return final
