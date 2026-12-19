import re
import threading
from functools import lru_cache

from estnltk import Text

_local = threading.local()

# Characters that would break tsquery `raw` syntax
_TSQUERY_UNSAFE = re.compile(r"[^\w\-]", re.UNICODE)

# Estonian function words that add noise to the index
STOPWORDS = {
    "ja", "või", "ning", "aga", "et", "kui", "see", "olema", "ka", "veel",
    "siis", "kuid", "ei", "mis", "kes", "oma", "ta", "ma", "sa", "me",
}

# Punctuation / numeral POS tags from Vabamorf we do not want to index
SKIP_POS = {"Z"}

def _analyser():
    """One Text pipeline warm-up per thread (Vabamorf is not thread-safe)."""
    if not getattr(_local, "warm", False):
        Text("soojendus").tag_layer("morph_analysis")
        _local.warm = True
    return Text

def lemmatize(text: str, *, split_compounds: bool = True) -> list[str]:
    """
    Estonian text -> list of lemmas (position-preserving, so phrase search works).

    'Puudega inimeste kaartide väljastamine' ->
        ['puue', 'inimene', 'kaart', 'väljastamine', ...]
    """
    if not text or not text.strip():
        return []

    Txt = _analyser()
    doc = Txt(text)
    doc.tag_layer("morph_analysis")

    lemmas: list[str] = []
    for span in doc.morph_analysis:
        ann = span.annotations[0]          # disambiguated best analysis
        if ann.partofspeech in SKIP_POS:
            continue

        lemma = (ann.lemma or span.text).lower().replace("_", "").replace("=", "")
        lemma = _TSQUERY_UNSAFE.sub("", lemma)
        if not lemma or lemma in STOPWORDS:
            continue

        lemmas.append(lemma)

        # Estonian compounds: "töövõimetoetus" -> "töövõime" + "toetus"
        if split_compounds:
            parts = [p for p in (ann.root_tokens or ()) if len(p) > 2]
            if len(parts) > 1:
                lemmas.extend(p.lower() for p in parts)

    return lemmas

def lemmatized_text(text: str) -> str:
    return " ".join(lemmatize(text))

@lru_cache(maxsize=2048)
def lemmatize_query(q: str) -> tuple[str, ...]:
    """Cached lemmatisation of user queries (same searches repeat a lot)."""
    return tuple(lemmatize(q))