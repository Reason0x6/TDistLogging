"""Fuzzy search across every field of a batch and its linked records.

SQLite has no trigram/fuzzy matching, so batches are matched in Python.
Each batch is flattened to one lowercase text blob (batch fields, fermentation,
wash, both spirit runs, totals and every product), then every word of the query
must match that blob:

* exact substring match           -> score 1.0
* close spelling (difflib ratio)  -> score = ratio, if >= FUZZY_THRESHOLD
  (only for words of 4+ letters; numbers and short words must match exactly,
  so "1.05" or "rum" don't pull in unrelated batches)

Results are ranked by average word score, then newest batch first.
"""
import re
from datetime import date, datetime
from decimal import Decimal
from difflib import SequenceMatcher

from distillery.models import Batch

FUZZY_THRESHOLD = 0.75
MIN_FUZZY_LEN = 4
SKIP_FIELDS = {'id', 'updated_at'}
WORD_RE = re.compile(r"[\w.%]+")


def _format_value(value):
    """Return the searchable string forms of a single field value."""
    if value is None or value == '':
        return []
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        # ISO plus the Australian d/m/Y form people are likely to type.
        return [value.isoformat(), value.strftime('%d/%m/%Y'), value.strftime('%d %B %Y')]
    if isinstance(value, Decimal):
        plain = format(value.normalize(), 'f')
        return [str(value), plain] if plain != str(value) else [plain]
    if isinstance(value, float):
        return [f"{value:g}", str(value)]
    return [str(value)]


def _record_text(record):
    """All concrete field values of one model instance (no FKs, no ids)."""
    if record is None:
        return []
    parts = []
    for field in record._meta.concrete_fields:
        if field.name in SKIP_FIELDS or field.is_relation:
            continue
        parts.extend(_format_value(getattr(record, field.attname)))
    return parts


def batch_search_text(batch):
    """Flatten a batch and everything linked to it into one lowercase string."""
    parts = _record_text(batch)
    for record in (batch.fermentation, batch.wash, batch.spirit_1, batch.spirit_2, batch.totals):
        parts.extend(_record_text(record))
    if batch.totals is not None:
        for product in batch.totals.products.all():
            parts.extend(_record_text(product))
    return ' '.join(parts).lower()


def _term_score(term, text, words):
    if term in text:
        return 1.0
    if len(term) < MIN_FUZZY_LEN or not any(c.isalpha() for c in term):
        return 0.0
    best = 0.0
    for word in words:
        # Cheap length pre-filter before the more expensive ratio.
        if abs(len(word) - len(term)) > len(term) // 2:
            continue
        best = max(best, SequenceMatcher(None, term, word).ratio())
    return best if best >= FUZZY_THRESHOLD else 0.0


def search_batches(query):
    """Return batches matching every word of ``query``, best match first."""
    terms = WORD_RE.findall(query.lower())
    if not terms:
        return []

    batches = (
        Batch.objects
        .select_related('fermentation', 'wash', 'spirit_1', 'spirit_2', 'totals')
        .prefetch_related('totals__products')
    )

    results = []
    for batch in batches:
        text = batch_search_text(batch)
        words = set(WORD_RE.findall(text))
        scores = []
        for term in terms:
            score = _term_score(term, text, words)
            if score == 0.0:
                break
            scores.append(score)
        else:
            results.append((sum(scores) / len(scores), batch))

    results.sort(key=lambda r: (-r[0], -r[1].batch_number))
    return [batch for _, batch in results]
