import json
import logging
import os

# startup init
if __name__ == "__main__":
    import django
    os.environ['DJANGO_SETTINGS_MODULE'] = 'rfk.settings'
    django.setup()
    logger = logging.getLogger(__name__)
    logging.basicConfig(
        filename='tools_worker.log', 
        level=logging.INFO,
        format="%(asctime)s;%(levelname)s;%(message)s", 
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    logger.info('Started')

from django.conf import settings

from main.models import RFK

def read_icf_codes_from_json_to_dict() -> dict:
    """loe andmed who andmebaasist alla laetud json failist sõnastikku"""
    data_dir = settings.BASE_DIR / 'main' / 'static' / 'main' / 'data'
    icf_entities_json_path = os.path.join(
        data_dir,
        'downloaded_entities_icf_v_1.0.0.json'
    )
    with open(icf_entities_json_path, 'r', encoding='utf-8') as f:
        icf_entities = json.load(f)

    print(
        f"\nRFK koodid (kokku {len(icf_entities)}) edukalt loetud failist:\n{icf_entities_json_path}"
    )
    return icf_entities

# getters
def get_code(
    icf_entities: dict,
    entity: dict
)->str:
    """tagasta kood kujul d455 või kui blokk, siis koodivahemik nt d410-430"""
    if icf_entities[entity]['en'].get('code'):
        return icf_entities[entity]['en'].get('code')
    elif icf_entities[entity]['et'].get('codeRange'):
        return icf_entities[entity]['et'].get('codeRange')
    else:
        return ""

def get_title(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->str:
    """tagasta koodi nimetus"""
    if icf_entities[entity][lang].get('title'):
        return icf_entities[entity][lang].get('title')['@value']
    else:
        return ""


def get_definition(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->str:
    """tagasta koodi kirjeldus"""
    if icf_entities[entity][lang].get('definition'):
        return icf_entities[entity][lang].get('definition')['@value']
    else:
        return ""

def get_inclusions(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->str:
    """tagasta sõnena loetelu kaasaarvamistest"""
    if icf_entities[entity][lang].get('inclusion'):
        inclusions = [
            inclusion['label']['@value']
            for inclusion
            in icf_entities[entity][lang]['inclusion']
        ]
        return "; ".join(inclusions)
    else:
        return ""

def get_exclusions(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->str:
    """tagasta sõnena loetelu välistamistest"""
    if icf_entities[entity][lang].get('exclusion'):
        exclusions = [
            # [
            #     get_code(exclusion.get('linearizationReference')),
            #     get_title(exclusion.get('linearizationReference'))
            # ]
            " ".join(
                [
                    f"{get_title(icf_entities, exclusion.get('linearizationReference'))}",
                    f"({get_code(icf_entities, exclusion.get('linearizationReference'))})"
                ]
            )
            for exclusion
            in icf_entities[entity][lang]['exclusion']
            if exclusion.get('linearizationReference')
        ]
        return "; ".join(exclusions)
    else:
        return ""

def get_children(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->dict:
    """tagasta loetelu alamkoodidest"""
    children = {}
    if icf_entities[entity][lang].get('child'):
        for child in icf_entities[entity][lang]['child']:
            children[get_code(icf_entities, child)] = {
                'title': get_title(icf_entities, child, lang=lang),
                'definition': get_definition(icf_entities, child, lang=lang)
            }
    else:
        return {}
    return children

def get_parent(
    icf_entities: dict,
    entity: dict,
    lang: str = 'et'
)->str:
    """tagasta ülemkood"""
    if icf_entities[entity][lang].get('parent'):
        return get_code(icf_entities, icf_entities[entity][lang]['parent'][0])
    else:
        return ""

# töötlemine andmebaasi jaoks sobilikule kujule
def make_icf_dict_from_entities(
    icf_entities: dict
)->dict:
    """töötle WHO veebist koodide info andmebaasi struktuurile vastavaks"""
    icf_dict = {}
    version = '1.0.0'
    for entity in icf_entities:
        code = (
            icf_entities[entity]['en'].get('code')
            if icf_entities[entity]['en'].get('code')
            else icf_entities[entity]['et'].get('codeRange')
        )
        if code:
            selected = '1' if icf_entities[entity]['en'].get('code') else '0'
            Dimension = code[0]
            Chapter = code[1] if len(code) > 1 else '0'
            SecondLevel = code[2:4] if len(code) > 2 else '0'
            ThirdLevel = code[4] if (len(code) > 4 and selected == '1') else '0'
            FourthLevel = code[5] if (len(code) > 5 and selected == '1') else '0'
            parent = get_parent(icf_entities, entity, lang='et')
            leafnode = 0 if get_children(icf_entities, entity, lang='et') else 1
            Title = get_title(icf_entities, entity, lang='en')
            Translated_title = get_title(icf_entities, entity, lang='et')
            Description = get_definition(icf_entities, entity, lang='en')
            Translated_description = get_definition(icf_entities, entity, lang='et')
            Inclusions = get_inclusions(icf_entities, entity, lang='en')
            Translated_inclusions = get_inclusions(icf_entities, entity, lang='et')
            Exclusions = get_exclusions(icf_entities, entity, lang='en')
            Translated_exclusions = get_exclusions(icf_entities, entity, lang='et')
            icf_dict[code] = {
                'version': version,
                'Dimension': Dimension, # 'b',
                'Chapter': Chapter, # '1',
                'Block': '-', # ignoreerime
                'SecondLevel': SecondLevel,
                'ThirdLevel': ThirdLevel,
                'FourthLevel': FourthLevel,
                'levelno': 0, # ignoreerime
                'code': code,
                'parent': parent,
                'mlsort': 0, # ignoreerime
                'leafnode': leafnode,
                'Title': Title,
                'Description': Description,
                'Inclusions': Inclusions,
                'Exclusions': Exclusions,
                'selected': selected,
                'Translated_title': Translated_title,
                'Translated_description': Translated_description,
                'Translated_inclusions': Translated_inclusions,
                'Translated_exclusions': Translated_exclusions,
            }
        else:
            print("Jätame vahele:", get_title(icf_entities, entity))
    return icf_dict

# andmebaasi uue klassifikaatoriversiooni lisamine
def add_icf_codes_to_database(icf_dict: dict)->None:
    """lisa andmed andmebaasi"""
    for key in icf_dict:
        uus_rida = RFK(**icf_dict[key])
        uus_rida.save()

if __name__ == "__main__":
    rows = RFK.objects.all()
    print("Algne andmebaasi ridade arv:", rows.count())
    icf_entities = read_icf_codes_from_json_to_dict()
    icf_dict = make_icf_dict_from_entities(icf_entities)
    print("Ettevalmistatud koodiridu:", len(icf_dict))
    add_icf_codes_to_database(icf_dict)
    rows = RFK.objects.all()
    print("Lõplik andmebaasi ridade arv:", rows.count())
    
# cleanup
if __name__ == "__main__":
    logger.info('Done.')