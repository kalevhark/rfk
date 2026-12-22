from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db import models
from django.db.models import F, Q, Value
from .highlight import make_headline, match_spans
from .nlp import lemmatize_query

CONFIG = "simple"


class RFKQuerySet(models.QuerySet):
    """
    page = RFK.objects.search("puudega inimese kaart")[:20]

    # 3 snippets, ±6 words context
    for d in page.highlight("puudega inimese kaart"):
        print(d.headline_Translated_description, d.Translated_description)

    # detail view: mark EVERY matching fragment in the whole document
    doc = RFK.objects.filter(pk=pk).highlight(q, mark_all_matches=True)[0]

    # phrase mode marks the whole inflected phrase as one <mark>
    RFK.objects.search(q, mode="phrase")[:20].highlight(q, mode="phrase")

    """

    def update_search_vector(self):
        return self.update(
            search_vector=(
                SearchVector("code_lemmas", weight="A", config=CONFIG)
                + SearchVector("Translated_title_lemmas", weight="B", config=CONFIG)
                + SearchVector("Translated_description_lemmas",  weight="C", config=CONFIG)
            )
        )

    @staticmethod
    def _tsquery(user_input, *, mode="and", prefix=True):
        lemmas = lemmatize_query(user_input)
        if not lemmas:
            return None
        if mode == "phrase":
            return SearchQuery(" <-> ".join(lemmas), search_type="raw", config=CONFIG)
        op = " & " if mode == "and" else " | "
        terms = [f"{l}:*" if prefix else l for l in lemmas]
        return SearchQuery(op.join(terms), search_type="raw", config=CONFIG)

    def search(self, user_input, *, mode="and"):
        q = self._tsquery(user_input, mode=mode)
        if q is None:
            return self.none()
        q_in_fields = (
            self.annotate(
                rank=SearchRank(
                    F("search_vector"), 
                    q, 
                    normalization=Value(32)
                )
            )
            .filter(Q(search_vector=q) | Q(Translated_description__icontains=user_input))
            .order_by("-rank")
        )
        return q_in_fields

    # ---- highlighting happens on the PAGE only, never on the whole result set ----
    def highlight(
        self, 
        user_input, *, 
        mode="or", 
        prefix=True, 
        fields=(
            "code", 
            "Translated_description", 
            "Translated_title"
        ),
        radius=60, 
        max_fragments=3, 
        mark_all_matches=False
    ):
        """
        Returns a *list* of objects with .headline_<field> attributes.
        mark_all_matches=True -> every matching lemma in the full text is marked.
        """
        q_lemmas = lemmatize_query(user_input)
        objs = list(self)
        for obj in objs:
            for f in fields:
                text  = getattr(obj, f) or ""
                lmap  = getattr(obj, f"{f}_lemma_map", None) or []
                spans = match_spans(lmap, q_lemmas, mode=mode, prefix=prefix)
                setattr(obj, f"headline_{f}", make_headline(
                    text, spans, radius=radius,
                    max_fragments=None if mark_all_matches else max_fragments))
                setattr(obj, f"hits_{f}", len(spans))
        return objs
