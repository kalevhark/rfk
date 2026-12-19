from django.contrib.postgres.search import (
    SearchHeadline, SearchQuery, SearchRank, SearchVector,
)
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Greatest

from .nlp import lemmatize_query

CONFIG = "simple"  # lemmas are already normalised – do NOT stem them again


class RFKQuerySet(models.QuerySet):

    # ---------- indexing ----------
    def update_search_vector(self):
        return self.update(
            search_vector=(
                SearchVector("Translated_title_lemmas", weight="A", config=CONFIG)
                + SearchVector("Translated_description_lemmas", weight="B", config=CONFIG)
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
        return qs.order_by("-rank")

    def search_with_highlight(self, user_input: str, **kw):
        """Rank on lemmas, but highlight the ORIGINAL Estonian surface forms."""
        query = self._build_tsquery(user_input, **kw)
        if query is None:
            return self.none()

        return (
            self.annotate(
                rank=SearchRank(F("search_vector"), query),
                translated_title_marked=SearchHeadline(
                    "Translated_title",
                    SearchQuery(
                        " | ".join(lemmatize_query(user_input)),
                        search_type="raw", config=CONFIG,
                    ),
                    # start_sel="<mark>", stop_sel="</mark>",
                    max_words=40, min_words=20, config=CONFIG,
                ),
                translated_description_marked=SearchHeadline(
                    "Translated_description",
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
                TrigramSimilarity("Translated_title", user_input),
                TrigramSimilarity("Translated_description", user_input),
            )
        )
        cond = Q(trgm__gt=0.25)
        if query is not None:
            cond |= Q(search_vector=query)
        return qs.filter(cond).order_by("-trgm")