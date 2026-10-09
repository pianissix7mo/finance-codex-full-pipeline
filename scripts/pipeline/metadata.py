"""Long publishing metadata normalization."""
import re
from .io import Blocked

TAG = re.compile(r'#[\w\u3400-\u9fff]+', re.UNICODE)


def normalize_metadata(data):
    title = str(data.get('title', '')).strip()
    description = str(data.get('description', '')).strip()
    if not title or len(title) > 100:
        raise Blocked('METADATA_TITLE', 'Title must contain 1–100 characters')
    existing = TAG.findall(description)
    tags, seen = [], set()

    def add(tag):
        tag = str(tag)
        tag = tag if tag.startswith('#') else '#' + tag
        if not TAG.fullmatch(tag):
            raise Blocked('INVALID_HASHTAG', 'Hashtags must be individual words without spaces')
        if tag.casefold() not in seen:
            tags.append(tag)
            seen.add(tag.casefold())

    for tag in existing:
        add(tag)
    candidates = data.get('hashtags', [])
    if not isinstance(candidates, list):
        raise Blocked('METADATA_HASHTAGS', 'hashtags must be an array of topic-relevant tags')
    for tag in candidates:
        add(tag)
    if not tags:
        raise Blocked('LONG_HASHTAGS', 'Provide topic-relevant hashtags')
    prose = TAG.sub('', description).strip()
    final = (prose + '\n\n' if prose else '') + ' '.join(tags)
    if len(final) > 5000:
        raise Blocked('METADATA_DESCRIPTION', 'Description exceeds 5000 characters')
    return {'title': title, 'description': final}
