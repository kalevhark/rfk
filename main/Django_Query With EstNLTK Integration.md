# Conversation
- conversationId: 9cde7381-0d98-4367-89b4-261726b40474
- endpoint: litellm
- title: Django Query With EstNLTK Integration
- exportAt: 19:43:55 GMT+0200 (Ida-Euroopa standardaeg)

## Options
- presetId: null
- model: claude-opus-5
- resendFiles: true
- iconURL: litellm
- spec: claude-opus-5
- maxContextTokens: 95000
- endpoint: litellm
- endpointType: custom
- title: Django Query With EstNLTK Integration

## History
**User**
Create Django query that uses https://github.com/estnltk/estnltk natural text search module


**AI**
{"type":"think","think":"I'm looking at how to write a Django query that uses EstNLTK's text search, so I need to work out which part of EstNLTK the user actually means. I'm thinking through its taggers, the Vabamorf morphological analyzer for lemmatization, and whether the search is meant to run through its PostgreSQL storage module.\n\nI'm weighing whether to lean on EstNLTK's PostgreSQL storage for the search, or to lemmatize the query myself and filter against a precomputed lemma field. Since Postgres' built-in Estonian text search config is uncertain, I'm leaning toward the simpler 'simple' config over a lemma column.\n\nI'm planning a quick web search to confirm the current EstNLTK API before writing the Django code, since I can't install the library here. The plan is a model with a lemmas field and a search vector, a lemmatize helper, population on save, and a query function with a trigram or icontains fallback.\n\nI'm going to check which EstNLTK module the user means, since the taggers, the Vabamorf lemmatizer and the PostgreSQL storage all fit the phrase \"text search,\" and I'm weighing a quick web search to confirm the current API before writing the Django code.\n\nI'm noting that Postgres has an Estonian snowball config, though I'm not sure whether it's in PG 17 or only 18. Either way, EstNLTK lemmas will serve Estonian better than snowball stemming, so I'll lean toward those. Next I'm sketching two approaches for the Django code, starting with EstNLTK lemmatization combined with Postgres full-text search through the ORM.\n\nNext I'm checking the EstNLTK 1.7 API for lemma extraction, using a morphological analysis layer with disambiguation, and planning to skip punctuation tokens.\n\nStill writing the search query building code...\n\nStill writing the Django migration and the Vabamorf caching setup...\n\nNow I'm settling on the response layout: install and overview first, then the lemmatizer module, models, the queryset manager, the migration, reindex command, usage examples, and a hybrid option with EstNLTK's Postgres collection.\n\n"}


**AI**
{"type":"tool_call","tool_call":{"id":"srvtoolu_01LEGJP7bzkPkNKRmzbRJWBH","name":"web_search","args":"","type":"tool_call"}}


**AI**
{"type":"tool_call","tool_call":{"id":"srvtoolu_01Ta6Aqd8znCZ1rbVixHYRWB","name":"web_search","args":"","type":"tool_call"}}


**AI**
Below is a complete, production‑shaped pattern for wiring **EstNLTK** (Estonian morphological analysis / lemmatisation) into **Django ORM queries** on PostgreSQL full‑text search. EstNLTK provides tokenization, morphological analysis, NER etc. for Estonian, and since 1.7 it is split into `estnltk_core`, `estnltk` (Vabamorf morph analysis, syntax, Postgres DB tools) and `estnltk_neural`.

The core idea: **Estonian is heavily inflected**, so `icontains` and Postgres stemmers fail. Instead you lemmatise *both* the indexed text and the user's query with EstNLTK, store lemmas in a `SearchVectorField` with the `simple` config, and search over it.

---

## 1. Install

```bash
pip install estnltk            # Vabamorf, taggers, postgres tools
pip install "psycopg[binary]"  # Django + Postgres
```

```python
# settings.py
INSTALLED_APPS = [
    ...,
    "django.contrib.postgres",   # required for SearchVector/SearchQuery/GinIndex
    "corpus",
]
```

---

## 2. `corpus/nlp.py` — EstNLTK lemmatiser (thread-safe, cached)

Vabamorf is expensive to initialise and is **not thread-safe**, so keep one instance per thread.

```python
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
```

---

## 3. `corpus/models.py`

```python
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

from .managers import DocumentQuerySet
from .nlp import lemmatized_text


class Document(models.Model):
    title = models.CharField(max_length=500)
    body = models.TextField()

    # EstNLTK output – what we actually search against
    title_lemmas = models.TextField(blank=True, editable=False)
    body_lemmas = models.TextField(blank=True, editable=False)
    search_vector = SearchVectorField(null=True, editable=False)

    updated_at = models.DateTimeField(auto_now=True)

    objects = DocumentQuerySet.as_manager()

    class Meta:
        indexes = [
            GinIndex(fields=["search_vector"], name="document_sv_gin"),
        ]

    def build_lemmas(self) -> None:
        self.title_lemmas = lemmatized_text(self.title)
        self.body_lemmas = lemmatized_text(self.body)

    def save(self, *args, **kwargs):
        self.build_lemmas()
        super().save(*args, **kwargs)
        type(self).objects.filter(pk=self.pk).update_search_vector()
```

---

## 4. `corpus/managers.py` — the Django query itself

```python
from django.contrib.postgres.search import (
    SearchHeadline, SearchQuery, SearchRank, SearchVector,
)
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Greatest

from .nlp import lemmatize_query

CONFIG = "simple"  # lemmas are already normalised – do NOT stem them again


class DocumentQuerySet(models.QuerySet):

    # ---------- indexing ----------
    def update_search_vector(self):
        return self.update(
            search_vector=(
                SearchVector("title_lemmas", weight="A", config=CONFIG)
                + SearchVector("body_lemmas", weight="B", config=CONFIG)
            )
        )

    # ---------- searching ----------
    @staticmethod
    def _build_tsquery(user_input: str, *, mode: str = "and", prefix: bool = True):
        """
        Turn a natural Estonian query into a SearchQuery over EstNLTK lemmas.
        mode: 'and' | 'or' | 'phrase'
        """
        lemmas = lemmatize_query(user_input)
        if not lemmas:
            return None

        if mode == "phrase":
            # lemma1 <-> lemma2 <-> lemma3  (adjacency is preserved by lemmatize())
            raw = " <-> ".join(lemmas)
            return SearchQuery(raw, search_type="raw", config=CONFIG)

        op = " & " if mode == "and" else " | "
        terms = [f"{l}:*" if prefix else l for l in lemmas]
        return SearchQuery(op.join(terms), search_type="raw", config=CONFIG)

    def search(self, user_input: str, *, mode: str = "and", min_rank: float = 0.0):
        query = self._build_tsquery(user_input, mode=mode)
        if query is None:
            return self.none()

        qs = (
            self.annotate(rank=SearchRank(F("search_vector"), query, normalization=Value(32)))
                .filter(search_vector=query)
        )
        if min_rank:
            qs = qs.filter(rank__gte=min_rank)
        return qs.order_by("-rank", "-updated_at")

    def search_with_highlight(self, user_input: str, **kw):
        """Rank on lemmas, but highlight the ORIGINAL Estonian surface forms."""
        query = self._build_tsquery(user_input, **kw)
        if query is None:
            return self.none()

        return (
            self.annotate(
                rank=SearchRank(F("search_vector"), query),
                headline=SearchHeadline(
                    "body",
                    SearchQuery(
                        " | ".join(lemmatize_query(user_input)),
                        search_type="raw", config=CONFIG,
                    ),
                    start_sel="<mark>", stop_sel="</mark>",
                    max_words=40, min_words=20, config=CONFIG,
                ),
            )
            .filter(search_vector=query)
            .order_by("-rank")
        )

    # ---------- graceful fallback for names / codes EstNLTK can't lemmatise ----------
    def search_fuzzy(self, user_input: str):
        """FTS on lemmas OR trigram similarity on raw text (needs pg_trgm)."""
        from django.contrib.postgres.search import TrigramSimilarity

        query = self._build_tsquery(user_input)
        qs = self.annotate(
            trgm=Greatest(
                TrigramSimilarity("title", user_input),
                TrigramSimilarity("body", user_input),
            )
        )
        cond = Q(trgm__gt=0.25)
        if query is not None:
            cond |= Q(search_vector=query)
        return qs.filter(cond).order_by("-trgm")
```

### Usage

```python
# Matches "puuetega inimeste kaarti", "puudega inimese kaardid", "puue", ...
Document.objects.search("puudega inimese kaart")

Document.objects.search("Euroopa puudega inimese kaart", mode="phrase")
Document.objects.search_with_highlight("töövõime hindamine")[:20]

# Combine freely with normal ORM
(Document.objects
    .search("digitaalne kaart")
    .filter(updated_at__year=2026)
    .select_related(...)
    .values("pk", "title", "rank")[:50])
```

---

## 5. Migration (index + extension)

```python
from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations

class Migration(migrations.Migration):
    dependencies = [("corpus", "0001_initial")]
    operations = [
        TrigramExtension(),
        # optional: keep the vector fresh purely in SQL for bulk loads
        migrations.RunSQL(
            sql="""
            CREATE FUNCTION corpus_document_sv() RETURNS trigger AS $$
            BEGIN
              NEW.search_vector :=
                setweight(to_tsvector('simple', coalesce(NEW.title_lemmas,'')), 'A') ||
                setweight(to_tsvector('simple', coalesce(NEW.body_lemmas,'')),  'B');
              RETURN NEW;
            END $$ LANGUAGE plpgsql;

            CREATE TRIGGER corpus_document_sv_trg
            BEFORE INSERT OR UPDATE OF title_lemmas, body_lemmas
            ON corpus_document FOR EACH ROW EXECUTE FUNCTION corpus_document_sv();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS corpus_document_sv_trg ON corpus_document;
            DROP FUNCTION IF EXISTS corpus_document_sv();
            """,
        ),
    ]
```

---

## 6. Bulk re-index command (EstNLTK is slow — batch it)

```python
# corpus/management/commands/reindex_estnltk.py
from django.core.management.base import BaseCommand
from corpus.models import Document
from corpus.nlp import lemmatized_text


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("--batch", type=int, default=500)

    def handle(self, *a, **o):
        qs = Document.objects.order_by("pk").iterator(chunk_size=o["batch"])
        buf = []
        for doc in qs:
            doc.title_lemmas = lemmatized_text(doc.title)
            doc.body_lemmas = lemmatized_text(doc.body)
            buf.append(doc)
            if len(buf) >= o["batch"]:
                Document.objects.bulk_update(buf, ["title_lemmas", "body_lemmas"])
                buf.clear()
        if buf:
            Document.objects.bulk_update(buf, ["title_lemmas", "body_lemmas"])
        Document.objects.all().update_search_vector()
        self.stdout.write(self.style.SUCCESS("Reindexed."))
```

---

## 7. Variant B — query EstNLTK's own Postgres collection, join back to Django

If your corpus already lives in an EstNLTK `PgCollection`, you can run a *linguistic* query (layer/attribute level) and feed the resulting ids into the Django ORM. In EstNLTK each text object in a collection is stored as a searchable JSON object in a PostgreSQL database, and the library provides an API for iterating over the subset of texts matching a filter criterion. Note that since 1.7.5 `PostgresStorage` must be imported via the long path `from estnltk.storage.postgres import PostgresStorage`.

```python
from django.conf import settings
from estnltk.storage.postgres import PostgresStorage, LayerQuery

from corpus.models import Document


def search_by_lemma_layer(lemma: str, *, pos: str | None = None, limit: int = 100):
    db = settings.DATABASES["default"]
    storage = PostgresStorage(
        host=db["HOST"], port=db["PORT"], dbname=db["NAME"],
        user=db["USER"], password=db["PASSWORD"], schema="estnltk", role=db["USER"],
    )
    try:
        collection = storage["documents"]

        q = LayerQuery("morph_analysis", lemma=lemma)
        if pos:
            q = q & LayerQuery("morph_analysis", partofspeech=pos)

        ids = [key for key, _ in collection.select(query=q, layers=[])][:limit]
    finally:
        storage.close()

    # Hand the linguistic hit-list back to the Django ORM
    return (Document.objects
            .filter(estnltk_key__in=ids)          # FK/int column pointing at collection id
            .order_by("-updated_at"))
```

Use `LayerQuery` for morphology/NER-aware matching (e.g. "only where *kaart* is a noun"), `IndexQuery`/`SliceQuery` for id ranges, and combine them with `&` / `|`.

---

## 8. Why not just `config='estonian'`?

PostgreSQL does ship a Snowball Estonian stemmer — a Snowball dictionary takes a language parameter identifying the stemmer, and the available values include `estonian` (PG 17+; `estonian_stem` appears in the dictionary list). So `SearchVector("body", config="estonian")` is a zero‑dependency fallback. But Snowball only chops suffixes — it will not handle *astmevaheldus* (`raamat/raamatu`, `tuba/toa`, `käsi/kätt`) or compounds, where Vabamorf/EstNLTK does. A good production setup is:

```python
search_vector = (
    SearchVector("title_lemmas", weight="A", config="simple")   # EstNLTK
  + SearchVector("body_lemmas",  weight="B", config="simple")   # EstNLTK
  + SearchVector("title",        weight="C", config="estonian") # Snowball safety net
)
```

**Performance tips:** never call EstNLTK inside a request for indexing (use Celery/management command); cache query lemmatisation (`lru_cache` above); warm Vabamorf at worker start (`Text("x").tag_layer("morph_analysis")` in `AppConfig.ready()` for prefork workers); and keep `tag_layer("morph_analysis")` only — don't tag syntax/NER layers unless you query them.

Want me to adapt this to a specific model of yours (e.g. searching disability-assessment decision texts or RFK classifier descriptions), or package it as a reusable `django-estnltk-search` app with tests?


**AI**
{"type":"think","think":"I realize the answer I already gave was complete, yet the tool calls arrived after it, which is an odd ordering. So I'll restate the final answer, now including citations.\n\n"}


**AI**
Here's a complete, production‑shaped pattern for wiring **EstNLTK** into Django ORM queries on PostgreSQL.

**Background:** EstNLTK provides common NLP functionality such as paragraph, sentence and word tokenization, morphological analysis, named entity recognition, etc. for Estonian, and as of version 1.7 it is split into 3 packages: `estnltk_core` (core data structures), `estnltk` (Vabamorf morphological analysis, syntactic parsing, system taggers and Postgres database tools), and `estnltk_neural`.

The core idea: **Estonian is heavily inflected**, so `icontains` and Snowball stemmers fail. Lemmatise *both* indexed text and the user's query with EstNLTK, store lemmas in a `SearchVectorField` with the `simple` config, and search over that.

---

## 1. Install

```bash
pip install estnltk
pip install "psycopg[binary]"
```

```python
# settings.py
INSTALLED_APPS = [..., "django.contrib.postgres", "corpus"]
```

---

## 2. `corpus/nlp.py` — EstNLTK lemmatiser (thread-safe, cached)

```python
import re, threading
from functools import lru_cache
from estnltk import Text

_local = threading.local()
_TSQUERY_UNSAFE = re.compile(r"[^\w\-]", re.UNICODE)

STOPWORDS = {"ja","või","ning","aga","et","kui","see","olema","ka","veel",
             "siis","kuid","ei","mis","kes","oma","ta","ma","sa","me"}
SKIP_POS = {"Z"}   # punctuation


def _warm():
    """Vabamorf is not thread-safe → one warm pipeline per thread."""
    if not getattr(_local, "warm", False):
        Text("soojendus").tag_layer("morph_analysis")
        _local.warm = True


def lemmatize(text: str, *, split_compounds: bool = True) -> list[str]:
    """'Puudega inimeste kaartide väljastamine' -> ['puue','inimene','kaart','väljastamine']"""
    if not text or not text.strip():
        return []
    _warm()
    doc = Text(text)
    doc.tag_layer("morph_analysis")

    lemmas: list[str] = []
    for span in doc.morph_analysis:
        ann = span.annotations[0]              # disambiguated best analysis
        if ann.partofspeech in SKIP_POS:
            continue
        lemma = (ann.lemma or span.text).lower().replace("_", "").replace("=", "")
        lemma = _TSQUERY_UNSAFE.sub("", lemma)
        if not lemma or lemma in STOPWORDS:
            continue
        lemmas.append(lemma)

        if split_compounds:                    # "töövõimetoetus" -> "töövõime" + "toetus"
            parts = [p for p in (ann.root_tokens or ()) if len(p) > 2]
            if len(parts) > 1:
                lemmas.extend(p.lower() for p in parts)
    return lemmas


def lemmatized_text(text: str) -> str:
    return " ".join(lemmatize(text))


@lru_cache(maxsize=2048)
def lemmatize_query(q: str) -> tuple[str, ...]:
    return tuple(lemmatize(q))
```

---

## 3. `corpus/models.py`

```python
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models
from .managers import DocumentQuerySet
from .nlp import lemmatized_text


class Document(models.Model):
    title = models.CharField(max_length=500)
    body = models.TextField()

    title_lemmas = models.TextField(blank=True, editable=False)   # EstNLTK output
    body_lemmas = models.TextField(blank=True, editable=False)
    search_vector = SearchVectorField(null=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    objects = DocumentQuerySet.as_manager()

    class Meta:
        indexes = [GinIndex(fields=["search_vector"], name="document_sv_gin")]

    def save(self, *args, **kwargs):
        self.title_lemmas = lemmatized_text(self.title)
        self.body_lemmas = lemmatized_text(self.body)
        super().save(*args, **kwargs)
        type(self).objects.filter(pk=self.pk).update_search_vector()
```

---

## 4. `corpus/managers.py` — the Django query itself

```python
from django.contrib.postgres.search import (
    SearchHeadline, SearchQuery, SearchRank, SearchVector, TrigramSimilarity)
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Greatest
from .nlp import lemmatize_query

CONFIG = "simple"   # lemmas are already normalised – do NOT stem them again


class DocumentQuerySet(models.QuerySet):

    def update_search_vector(self):
        return self.update(search_vector=(
            SearchVector("title_lemmas", weight="A", config=CONFIG)
          + SearchVector("body_lemmas",  weight="B", config=CONFIG)))

    @staticmethod
    def _tsquery(user_input: str, *, mode: str = "and", prefix: bool = True):
        lemmas = lemmatize_query(user_input)
        if not lemmas:
            return None
        if mode == "phrase":                       # adjacency preserved by lemmatize()
            return SearchQuery(" <-> ".join(lemmas), search_type="raw", config=CONFIG)
        op = " & " if mode == "and" else " | "
        terms = [f"{l}:*" if prefix else l for l in lemmas]
        return SearchQuery(op.join(terms), search_type="raw", config=CONFIG)

    def search(self, user_input: str, *, mode: str = "and", min_rank: float = 0.0):
        q = self._tsquery(user_input, mode=mode)
        if q is None:
            return self.none()
        qs = (self.annotate(rank=SearchRank(F("search_vector"), q, normalization=Value(32)))
                  .filter(search_vector=q))
        if min_rank:
            qs = qs.filter(rank__gte=min_rank)
        return qs.order_by("-rank", "-updated_at")

    def search_with_highlight(self, user_input: str, **kw):
        """Rank on lemmas, highlight the ORIGINAL Estonian surface forms."""
        q = self._tsquery(user_input, **kw)
        if q is None:
            return self.none()
        return (self.annotate(
                    rank=SearchRank(F("search_vector"), q),
                    headline=SearchHeadline(
                        "body",
                        SearchQuery(" | ".join(lemmatize_query(user_input)),
                                    search_type="raw", config=CONFIG),
                        start_sel="<mark>", stop_sel="</mark>",
                        max_words=40, min_words=20, config=CONFIG))
                    .filter(search_vector=q).order_by("-rank"))

    def search_fuzzy(self, user_input: str):
        """Fallback for names/codes EstNLTK can't lemmatise (needs pg_trgm)."""
        q = self._tsquery(user_input)
        qs = self.annotate(trgm=Greatest(TrigramSimilarity("title", user_input),
                                         TrigramSimilarity("body", user_input)))
        cond = Q(trgm__gt=0.25)
        if q is not None:
            cond |= Q(search_vector=q)
        return qs.filter(cond).order_by("-trgm")
```

### Usage

```python
# Matches "puuetega inimeste kaarti", "puudega inimese kaardid", "puue", ...
Document.objects.search("puudega inimese kaart")
Document.objects.search("Euroopa puudega inimese kaart", mode="phrase")
Document.objects.search_with_highlight("töövõime hindamine")[:20]

# Composes with the normal ORM
(Document.objects.search("digitaalne kaart")
         .filter(updated_at__year=2026)
         .values("pk", "title", "rank")[:50])
```

---

## 5. Variant B — query EstNLTK's own Postgres collection, join back to Django

In EstNLTK a collection is a set of texts stored in a database where each text object is stored as a searchable JSON object in PostgreSQL, and the library provides an API for iterating over a subset of texts that match a filter criterion. Note that `PostgresStorage` was removed from the short import path `estnltk.storage`; you must use the long path `from estnltk.storage.postgres import PostgresStorage`, and since 1.7.5 `add_collection` no longer creates collection indexes by default — only if the `create_index` flag is set, with indexes recommended to be created after data insertion.

```python
from django.conf import settings
from estnltk.storage.postgres import PostgresStorage, LayerQuery
from corpus.models import Document


def search_by_lemma_layer(lemma: str, *, pos: str | None = None, limit: int = 100):
    db = settings.DATABASES["default"]
    storage = PostgresStorage(host=db["HOST"], port=db["PORT"], dbname=db["NAME"],
                              user=db["USER"], password=db["PASSWORD"],
                              schema="estnltk", role=db["USER"])
    try:
        collection = storage["documents"]
        q = LayerQuery("morph_analysis", lemma=lemma)
        if pos:                                   # e.g. only where "kaart" is a noun
            q = q & LayerQuery("morph_analysis", partofspeech=pos)
        ids = [key for key, _ in collection.select(query=q, layers=[])][:limit]
    finally:
        storage.close()

    return Document.objects.filter(estnltk_key__in=ids).order_by("-updated_at")
```

Use `LayerQuery` for morphology/NER-aware matching, `IndexQuery`/`SliceQuery` for id ranges (`SliceQuery` is now importable from `estnltk.storage.postgres`), combined with `&` / `|`.

---

## 6. Why not just `config='estonian'`?

PostgreSQL does ship an Estonian Snowball stemmer: a Snowball dictionary requires a language parameter identifying which stemmer to use, and the available values include `estonian`, exposed as the `estonian_stem` dictionary in `pg_catalog`. So `SearchVector("body", config="estonian")` is a zero‑dependency fallback. But a Snowball algorithm only reduces common variant forms of words to a base or stem spelling — it won't handle *astmevaheldus* (`raamat/raamatu`, `käsi/kätt`) or compounds, where Vabamorf/EstNLTK does. Best of both:

```python
search_vector = (
    SearchVector("title_lemmas", weight="A", config="simple")    # EstNLTK
  + SearchVector("body_lemmas",  weight="B", config="simple")    # EstNLTK
  + SearchVector("title",        weight="C", config="estonian")  # Snowball safety net
)
```

**Performance:** never lemmatise for indexing inside a request (use Celery / a `reindex` management command with `bulk_update`); cache query lemmatisation (`lru_cache`); warm Vabamorf in `AppConfig.ready()`; tag only `morph_analysis`, not syntax/NER layers.

Want me to adapt this to one of your actual models — e.g. searching disability‑assessment decision texts or RFK classifier descriptions — or package it as a reusable `django-estnltk-search` app with tests?


