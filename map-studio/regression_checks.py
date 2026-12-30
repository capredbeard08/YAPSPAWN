import re
import regression_checks_base as _base
from regression_checks_base import *
UNIT_WORDS = _base.UNIT_WORDS
def _atomic_phrases(word_timings):
    raw = [str(item.get('word') or '').strip() for item in word_timings]
    raw = [word for word in raw if word]
    joined = []
    for word in raw:
        token = word.strip('“”‘’"')
        if joined and re.search(r'\d$', joined[-1].strip('“”‘’"')) and re.fullmatch(r'[,.،]\d+', token):
            joined[-1] += word
        else:
            joined.append(word)
    raw = joined
    phrases = []
    index = 0
    while index < len(raw):
        core = raw[index].strip('“”‘’"').strip()
        if not re.search(r'\d', core):
            index += 1
            continue
        text = core
        cursor = index + 1
        while cursor < len(raw):
            nxt = raw[cursor].strip('“”‘’"').strip()
            if nxt in {',', '.', '،'} and cursor + 1 < len(raw):
                after = raw[cursor + 1].strip('“”‘’"').strip()
                if re.fullmatch(r'\d+', after) and text[-1:].isdigit():
                    text += nxt + after
                    cursor += 2
                    continue
            if text[-1:] in {',', '.'} and re.fullmatch(r'\d+', nxt):
                text += nxt
                cursor += 1
                continue
            if nxt in {'%', '％'} and text[-1:].isdigit():
                text += '%'
                cursor += 1
                continue
            if text[-1:].isdigit() or text.endswith('%'):
                unit = nxt.rstrip(',.;:!?')
                if unit.casefold() in UNIT_WORDS:
                    text += ' ' + unit
                    cursor += 1
                    continue
            break
        if ',' in text or '.' in text or '%' in text or ' ' in text:
            phrases.append(text)
        index = cursor
    return phrases
def check_token_atomicity(word_timings, captions):
    failures = []
    cue_texts = [str(cue[2] if len(cue) > 2 else '') for cue in captions]
    for phrase in _atomic_phrases(word_timings):
        pattern = re.compile(r'(?<![\d.,])' + re.escape(phrase).replace(r'\ ', r'\s+') + r'(?![\d])')
        if not any(pattern.search(text) for text in cue_texts):
            failures.append({'kind': 'split-atomic-token', 'phrase': phrase})
    for index in range(len(cue_texts) - 1):
        left_words = cue_texts[index].split()
        right_words = cue_texts[index + 1].split()
        if not left_words or not right_words:
            continue
        last, first = left_words[-1], right_words[0]
        units = '|'.join(sorted(UNIT_WORDS))
        if ((re.search(r'\d,$', last) and re.match(r'^\d', first)) or (re.search(r'\d$', last) and re.match(r'^(?:\d{3}|%|' + units + r')$', first, re.IGNORECASE))):
            failures.append({'kind': 'split-at-cue-boundary', 'left': cue_texts[index], 'right': cue_texts[index + 1]})
        if (re.search(r'\d+\.$', last) or re.search(r'\d+\.\d$', last)) and re.match(r'^\d', first):
            failures.append({'kind': 'split-decimal', 'left': cue_texts[index], 'right': cue_texts[index + 1]})
    return (not failures, failures)
_base._atomic_phrases = _atomic_phrases
_base.check_token_atomicity = check_token_atomicity
run_all = _base.run_all
main = _base.main
