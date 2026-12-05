from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import random

"""
Workflow

1. Type into new_words.HUMAN, load into new_words.tsv.
2. Compare duplicates and similarities with words.tsv
2. Split randomly new_words.tsv into chunks
    load each chunk into an agent to create sentences
    dump it into agent_sentences/sentences_<x>.tsv
    load all sentences into a single file new_sentences.tsv
3. Check integrity between new_words.tsv and new_sentences.tsv (WORD ID)


new_words.HUMAN - insert new words in here
new_words.tsv - auto generated words with ids from new_words.HUMAN
"""

@dataclass
class Card:
    id :str
    text :str
    audio :str
    tags :str

    def english(self):
        return self.text.split("<br>")[0]

    def spanish(self):
        return self.text.split("<br>")[1]

    @property
    def ids(self) -> list[str]:
        tags = self.tags.split(' ')
        ids :list[str] = []
        for t in tags:
            if t.startswith('meta::id::'):
                ids.append(t.removeprefix('meta::id::'))
        return ids

    def __str__(self):
        return f"{self.id}\t{self.text}\t{self.audio}\t{self.tags}\t"

    @staticmethod
    def from_str(txt :str):
        id, text, audio, tags = txt.split('\t')
        return Card(id = id, text = text, audio = audio, tags = tags)


@dataclass
class Translation:
    english :str
    spanish :str
    tag :str | None
    translation_id :str

    def __str__(self):
        return f"{self.english}\t{self.spanish}\t{self.tag or ''}\t{self.translation_id}"

    def __init__(self, english :str, spanish :str, tag :str | None, translation_id :str | None = None) -> None:
        self.english = english.strip().capitalize()
        self.spanish = spanish.strip().capitalize()
        self.tag = tag
        if translation_id:
            self.translation_id = translation_id
        else:
            self.translation_id = format(random.getrandbits(48), 'x')

    @staticmethod
    def from_str(txt :str):
        english, spanish, tag, translation_id = txt.split('\t')
        if tag == '':
            tag = None
        return Translation(english, spanish, tag, translation_id)

    @staticmethod
    def from_human(txt :str, tag=None):
        english, spanish = txt.split('\t')
        return Translation(english, spanish, tag)

    @property
    def sort_key(self):
        return self.spanish + '\t' + self.english


def translations_from_human(filename) -> list[Translation]:
    lines = open(filename).read().splitlines()

    translations = []
    tag = None
    for line in lines:
        stripped = line.strip()
        if stripped == '':
            continue
        elif stripped.startswith('#'):
            tag = stripped[1:].strip()
            if tag == "None":
                tag = None
        else:
            translation = Translation.from_human(stripped, tag)
            translations.append(translation)

    return translations


def translations_from_machine(filename) -> list[Translation]:
    lines = open(filename).read().splitlines()

    translations = []
    for line in lines:
        stripped = line.strip()
        if stripped == '':
            continue

        translation = Translation.from_str(stripped)
        translations.append(translation)

    return translations

def load_cards(filename) -> list[Card]:
    lines = open(filename).read().splitlines()
    cards :list[Card] = []
    for line in lines:
        stripped = line.strip()
        if stripped == '':
            continue
        if stripped.startswith('#'):
            continue
        cards.append(Card.from_str(line))

    return cards

# def from_old_translations(filename) -> list[Translation]:
#     lines = open(filename).read().splitlines()
#     tranlations = []
#     for line in lines:
#         stripped = line.strip()
#         if stripped == '':
#             continue
#
#         spanish, english, tag = line.split('\t')
#         tranlations.append(Translation(spanish=spanish, english=english, tag=tag))
#     return tranlations

def save_translations(filename, translations :list[Translation]):
    with open(filename, 'w') as f:
        for t in translations:
            f.write(str(t) + '\n')

def print_missing(cards: list[Card], translations :list[Translation]):
    ids_to_cards = defaultdict(list)
    ids_to_translations = {}

    for c in cards:
        for id in c.ids:
            ids_to_cards[id].append(c)

    for t in translations:
        ids_to_translations[t.translation_id] = t

    for id, cards in ids_to_cards.items():
        if len(cards) > 1:
            word = None
            if id in ids_to_translations:
                word = ids_to_translations[id]
            print(f"Cards test the same word id {id}, {word}:")
            for c in cards:
                print(f"    {c.id}, {c.text}")

        if id not in ids_to_translations:
            print(f"Card has no translation equivalent {cards[0]}")

    for id, translation in ids_to_translations.items():
        if id not in ids_to_cards:
            print(f"Translation has no card equivalent: {translation}")

def print_cloze_count_mismatch(cards :list[Card]):
    for card in cards:
        clozes = card.text.count('{{')
        ids = len(card.ids)

        if clozes != ids:
            print(f"Card has wrong cloze number: {card}")

if __name__ == '__main__':
    translations = translations_from_machine('words.tsv')
    cards = load_cards('cards.tsv')
    print_missing(cards, translations)
    print_cloze_count_mismatch(cards)






