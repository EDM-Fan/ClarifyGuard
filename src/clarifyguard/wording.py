"""Shared plain-English wording helpers."""
import re

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
    "for", "from", "had", "has", "have", "her", "his", "if", "in", "is",
    "it", "its", "no", "not", "non", "of", "on", "or", "that", "the",
    "than", "their", "these", "this", "those", "to", "was", "were",
    "when", "while", "with", "without",
}


def humanize(name: str) -> str:
    """Turn a snake_case identifier into readable words."""
    return str(name).replace("_", " ").strip()


def _split_words(text: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text))
    return re.findall(r"[a-z0-9]+", spaced.lower())


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _word_matches(left: str, right: str) -> bool:
    if left == right:
        return True
    return len(left) >= 4 and len(right) >= 4 and (
        left.startswith(right) or right.startswith(left)
    )


def _contains_stem(words: list[str], needle: str) -> bool:
    return any(_word_matches(word, needle) for word in words)


def action_contains_resource(action: str, resource: str) -> bool:
    """True when all meaningful words of the resource already occur in the action."""
    action_words = [_stem(word) for word in _split_words(action)]
    resource_words = [_stem(word) for word in _split_words(resource)]
    if not action_words or not resource_words:
        return False
    return all(_contains_stem(action_words, word) for word in resource_words)


def phrase_action_object(action: str, resource: str, preposition: str = " ") -> str:
    """Join an action and its object, omitting the object if the action already has it."""
    if action_contains_resource(action, resource):
        return str(action)
    return f"{action}{preposition}{resource}"


def condition_is_grounded(condition: str, sentence: str) -> bool:
    """True when the condition's meaningful words are mostly supported by the sentence.

    Paraphrases can add a few words, but at least half the condition must come
    from the sentence and at least one meaningful word must match.
    """
    sentence_words = [_stem(word) for word in _split_words(sentence)]
    content_words = [
        word for word in _split_words(condition) if word not in _STOPWORDS
    ]
    if not content_words:
        return False
    matches = sum(
        _contains_stem(sentence_words, _stem(word)) for word in content_words
    )
    return matches > 0 and matches * 2 >= len(content_words)
