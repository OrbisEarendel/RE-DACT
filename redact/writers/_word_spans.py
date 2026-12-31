"""Look up the words that overlap detected character ranges."""

from bisect import bisect_right
from collections.abc import Iterator, Sequence

from redact.entity import Entity, NormalizedDoc, Word


class WordSpanIndex:
    def __init__(self, doc: NormalizedDoc):
        self._spans: list[tuple[int, int, Word]] = []
        ends: list[int] = []
        ordered = True
        for start, end, ref in doc.spans:
            if not isinstance(ref, Word) or start >= end:
                continue
            if ends and start < ends[-1]:
                ordered = False
            self._spans.append((start, end, ref))
            ends.append(end)
        self._ends = ends if ordered else None

    def words(self, entity: Entity) -> Iterator[Word]:
        if entity.start >= entity.end:
            return
        if self._ends is None:
            for start, end, word in self._spans:
                if start < entity.end and entity.start < end:
                    yield word
            return

        first = bisect_right(self._ends, entity.start)
        for pos in range(first, len(self._spans)):
            start, _, word = self._spans[pos]
            if start >= entity.end:
                break
            yield word


def find_words_for_entities(ents: Sequence[Entity], doc: NormalizedDoc) -> list[tuple[Word, str]]:
    if not ents:
        return []
    index = WordSpanIndex(doc)
    return [(word, ent.type.upper()) for ent in ents for word in index.words(ent)]
