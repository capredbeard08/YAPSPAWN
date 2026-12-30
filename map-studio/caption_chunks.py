import re
import caption_chunks_base as _base
from caption_chunks_base import *
_ORIGINAL_MERGE = _base._merge_atomic_raw
def _ends_digit(item):
    return bool(re.search(r'\d$', str(item.get('word') or '').strip().strip('“”‘’"')))
def _merge_atomic_raw(word_timings):
    joined = []
    for item in word_timings:
        raw = str(item.get('word') or '').strip()
        token = raw.strip('“”‘’"')
        if joined and _ends_digit(joined[-1]) and re.fullmatch(r'[,.،]\d+', token):
            prev = dict(joined[-1])
            prev['word'] = str(prev.get('word') or '') + raw
            joined[-1] = prev
        else:
            joined.append(item)
    return _ORIGINAL_MERGE(joined)
_base._merge_atomic_raw = _merge_atomic_raw
build_captions = _base.build_captions
display_word = _base.display_word
accent_index = _base.accent_index
