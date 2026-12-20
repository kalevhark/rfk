from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.db import models

from .managers import RFKQuerySet
from .nlp import lemma_map, lemmatized_text

# helpers
def lemma_fake_map_for_code(code: str) -> list[list]:
    """
    moodusta code kohta fake lemmade map
    [[0, 2, ['d4']], [0, 3, ['d45']], [0, 4, ['d450']],]
    """
    code_length = len(code)
    lemma_fake_map = []
    for start in range(code_length):
        for end in range(start+1, code_length+1):
            slice = code[start:end]
            if len(slice) > 1:
                lemma_fake_map.append([start, end, [slice]])
    return lemma_fake_map

    
# Create your models here.
class RFK(models.Model):
    version = models.CharField(max_length=6) # 'version': 'ICFEN2',
    Dimension = models.CharField(max_length=1) # 'Dimension': 'b',
    Chapter = models.CharField(max_length=1) # 'Chapter': '1',
    Block = models.CharField(max_length=1) # 'Block': '0',
    SecondLevel = models.CharField(max_length=2) # 'SecondLevel': '0',
    ThirdLevel = models.CharField(max_length=1) # 'ThirdLevel': '0',
    FourthLevel = models.CharField(max_length=1) # 'FourthLevel': '0',
    levelno = models.SmallIntegerField() # 'levelno': '2',
    code = models.CharField(max_length=9) # 'code': 'b1',
    parent = models.CharField(max_length=9) # 'parent': 'b',
    mlsort = models.SmallIntegerField() # 'mlsort': '1',
    leafnode = models.SmallIntegerField() # 'leafnode': '0',
    Title = models.TextField() # 'Title': 'MENTAL FUNCTIONS',
    Description = models.TextField() # 'Description': 'This chapter ...',
    Inclusions = models.TextField() # 'Inclusions': '',
    Exclusions = models.TextField() # 'Exclusions': '',
    selected = models.CharField(max_length=1) # 'selected': '1',
    Translated_title = models.TextField() # 'Translated_title': 'VAIMSED FUNKTSIOONID',
    Translated_description = models.TextField() # 'Translated_description': 'See peatükk käsitleb ...',
    Translated_inclusions = models.TextField() # 'Translated_inclusions': '',
    Translated_exclusions = models.TextField() # 'Translated_exclusions': ''

    # EstNLTK output – what we actually search against
    code_lemmas = models.TextField(blank=True, editable=False)
    Translated_title_lemmas = models.TextField(blank=True, editable=False)
    Translated_description_lemmas = models.TextField(blank=True, editable=False)
    code_lemma_map = models.JSONField(default=list, editable=False)
    Translated_title_lemma_map = models.JSONField(default=list, editable=False)
    Translated_description_lemma_map  = models.JSONField(default=list, editable=False)

    search_vector = SearchVectorField(null=True, editable=False)

    objects = RFKQuerySet.as_manager()

    def __str__(self):
        return self.code

    def __repr__(self):
        return self.code

    class Meta:
        ordering = ['Dimension', 'Chapter', 'SecondLevel', 'ThirdLevel', 'FourthLevel']
        indexes = [
            GinIndex(fields=["search_vector"], name="document_sv_gin"),
        ]

    def save(self, *args, **kwargs):
        self.code_lemma_map = lemma_fake_map_for_code(self.code)
        self.Translated_title_lemma_map = lemma_map(self.Translated_title)
        self.Translated_description_lemma_map  = lemma_map(self.Translated_description)
        self.code_lemmas = " ".join(l[2][0] for l in self.code_lemma_map)
        self.Translated_title_lemmas = " ".join(l[2][0] for l in self.Translated_title_lemma_map)
        self.Translated_description_lemmas  = " ".join(l[2][0] for l in self.Translated_description_lemma_map)
        super().save(*args, **kwargs)
        type(self).objects.filter(pk=self.pk).update_search_vector()

