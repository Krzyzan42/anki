import csv
import hashlib
import os
import re
from dataclasses import dataclass

from elevenlabs.client import ElevenLabs
from peewee import CharField, ForeignKeyField, Model, SqliteDatabase

elevenlabs_client = ElevenLabs(api_key=os.environ.get("ELEVENLABS_API_KEY"))
ELEVENLABS_VOICE_ID = "hFeIFfaOsIqH1YpJJFS0"
ELEVENLABS_MODEL_ID = "eleven_multilingual_v2"

CLOZE_NOTETYPE = 'Cloze'
ID_TAG_PREFIX = 'meta::id::'

SEPARATORS = {
    'tab': '\t', 'comma': ',', 'semicolon': ';',
    'space': ' ', 'pipe': '|', 'colon': ':',
}

# {{c1::word}} or {{c1::word::hint}} -> groups: number, word
CLOZE_RE = re.compile(r'\{\{c(\d+)::(.*?)(?:::.*?)?\}\}')
# <span class="h1">word</span> -> groups: number, word
HIGHLIGHT_RE = re.compile(r'<span class="h(\d+)">(.*?)</span>')
SOUND_RE = re.compile(r'\[sound:(.+)\]')
# [1 word] -> groups: number, word (the hand-written format of cards_new.csv)
MARKUP_RE = re.compile(r'\[(\d+) ([^\]]+)\]')

AUDIO_DIR = 'audio'
NEW_CARDS_FILE = 'cards_new.csv'
NEW_WORDS_FILE = 'words_new.csv'
EXPORT_FILE = 'cards_export.tsv'


# --- Database ----------------------------------------------------------------

# Deferred: bound to a file by `open_database`.
db = SqliteDatabase(None)


class BaseModel(Model):
    class Meta:
        database = db


# --- Anki export parsing -----------------------------------------------------

def read_header(filename: str) -> dict[str, str]:
    """Parse the leading `#key:value` lines of an Anki export."""
    header: dict[str, str] = {}
    with open(filename) as f:
        for line in f:
            if not line.startswith('#'):
                break
            key, _, value = line[1:].rstrip('\r\n').partition(':')
            header[key.strip()] = value.strip()
    return header


@dataclass(frozen=True)
class ClozeLayout:
    """Zero-based column positions of a Cloze row, derived from the header.

    A Cloze note spans three columns from the notetype column on:
    notetype, text, audio. Any column after the notetype is shifted by 2.
    """
    delimiter: str
    guid: int
    notetype: int
    text: int
    audio: int
    tags: int

    @staticmethod
    def from_header(header: dict[str, str]) -> 'ClozeLayout':
        notetype = int(header['notetype column']) - 1

        def shifted(key: str) -> int:
            col = int(header[key]) - 1
            return col + 2 if col > notetype else col

        return ClozeLayout(
            delimiter=SEPARATORS[header['separator']],
            guid=shifted('guid column'),
            notetype=notetype,
            text=notetype + 1,
            audio=notetype + 2,
            tags=shifted('tags column'),
        )


def get_lines(filename: str) -> list[str]:
    """Non-blank lines of a file."""
    with open(filename) as f:
        return [line for line in f.read().splitlines() if line.strip()]


# --- Models ------------------------------------------------------------------

class Card(BaseModel):
    english = CharField()
    spanish = CharField()
    audio = CharField()
    anki_id = CharField(null=True)

    @staticmethod
    def from_csv_row(row: list[str], header: dict[str, str]) -> 'Card':
        """Build a Cloze card from a parsed row and the export header."""
        layout = ClozeLayout.from_header(header)
        if row[layout.notetype] != CLOZE_NOTETYPE:
            raise ValueError(f"Not a Cloze row: {row[layout.notetype]!r}")

        english, spanish = row[layout.text].split('<br>', 1)
        sound = SOUND_RE.fullmatch(row[layout.audio].strip())
        if not sound:
            raise ValueError(f"Invalid audio field: {row[layout.audio]!r}")
        return Card(
            english=english,
            spanish=spanish,
            audio=sound.group(1),
            anki_id=row[layout.guid],
        )

    @staticmethod
    def from_markup(english: str, spanish: str) -> 'Card':
        """Build a card from `[n word]` markup (the inverse of `nice_string`).

        English gets `<span class="hN">` highlights, Spanish gets `{{cN::}}` clozes.
        """
        card = Card(
            english=MARKUP_RE.sub(r'<span class="h\1">\2</span>', english),
            spanish=MARKUP_RE.sub(r'{{c\1::\2}}', spanish),
            audio='',
        )
        card.rehash_audio()
        return card

    def spanish_without_clozes(self) -> str:
        return CLOZE_RE.sub(r'\2', self.spanish)

    def nice_string(self) -> str:
        """English and Spanish with markup replaced by `[n word]`.

        `<span class="hN">word</span>` and `{{cN::word}}` both become `[N word]`.
        """
        english = HIGHLIGHT_RE.sub(r'[\1 \2]', self.english)
        spanish = CLOZE_RE.sub(r'[\1 \2]', self.spanish)
        return f"{english}  -  {spanish}"

    def rehash_audio(self):
        spanish = self.spanish_without_clozes().lower()
        digest = hashlib.sha256(spanish.encode("utf-8")).hexdigest()[:16]
        self.audio = f'spanish_{digest}.mp3'

    @property
    def anki_audio(self) -> str:
        """The audio as an Anki field value: `[sound:<filename>]`."""
        return f'[sound:{self.audio}]'

    def generate_audio(self, dirname: str):
        """Generate an mp3 in `dirname` from the Spanish sentence with clozes removed.

        The filename is the card's `audio` field.
        """
        if not self.audio:
            raise ValueError("Card has no audio filename")
        path = os.path.join(dirname, self.audio)
        if os.path.exists(path):
            return

        audio = elevenlabs_client.text_to_speech.convert(
            text=self.spanish_without_clozes(),
            voice_id=ELEVENLABS_VOICE_ID,
            model_id=ELEVENLABS_MODEL_ID,
            output_format="mp3_44100_128",
        )
        with open(path, 'wb') as f:
            f.writelines(audio)

    def __str__(self) -> str:
        return f'{self.anki_id} {self.english} {self.spanish} {self.audio}'


class Word(BaseModel):
    word_id = CharField(unique=True)
    english = CharField()
    spanish = CharField()
    tag = CharField(null=True)

    @staticmethod
    def from_tsv_line(line: str) -> 'Word':
        fields = line.split('\t')
        if len(fields) != 4:
            raise ValueError(
                f"expected 4 tab-separated fields (english, spanish, tag, id), "
                f"got {len(fields)}: {line!r}")
        english, spanish, tag, word_id = fields
        return Word(
            word_id=word_id,
            english=english,
            spanish=spanish,
            tag=tag or None,
        )


class CardWord(BaseModel):
    card = ForeignKeyField(Card, backref='card_words')
    word = ForeignKeyField(Word, field='word_id', backref='card_words')


# --- Readers -----------------------------------------------------------------

class AnkiCardReader:
    """Reads Cloze notes from an Anki export (e.g. cards.tsv).

    `read()` returns the cards and the card-to-word links taken from the
    `meta::id::<word_id>` tags. Links may point at words that don't exist.
    """

    def read(self, filename: str = 'cards.tsv') -> tuple[list[Card], list[CardWord]]:
        header = read_header(filename)
        layout = ClozeLayout.from_header(header)

        cards: list[Card] = []
        card_words: list[CardWord] = []
        with open(filename, newline='') as f:
            rows = csv.reader(
                (line for line in f if not line.startswith('#')),
                delimiter=layout.delimiter,
                quotechar='"',
            )
            for row in rows:
                if not row or row[layout.notetype] != CLOZE_NOTETYPE:
                    continue
                card = Card.from_csv_row(row, header)
                cards.append(card)
                card_words.extend(
                    CardWord(card=card, word=tag.removeprefix(ID_TAG_PREFIX))
                    for tag in row[layout.tags].split()
                    if tag.startswith(ID_TAG_PREFIX)
                )
        return cards, card_words


class AnkiCardWriter:
    """Writes Cloze cards in the same format as cards.tsv.

    Cards must already be saved in the database (they are matched to their
    links by primary key).

    Each card gets one row: guid, notetype, text, audio, tags, where text is
    `<english><br><spanish>`, audio is `[sound:<filename>]` and tags are,
    sorted like Anki does, the `meta::id::<word_id>` tags built from
    `card_words` plus the topic tag of each linked word (from `words`).
    """

    HEADER = {
        'separator': 'tab',
        'html': 'true',
        'guid column': '1',
        'notetype column': '2',
        'tags column': '3',
    }

    def write(self, cards: list[Card], card_words: list[CardWord],
              words: list[Word], filename: str = 'cards.tsv') -> None:
        topics = {w.word_id: w.tag for w in words if w.tag}
        card_tags: dict[int, set[str]] = {}
        for cw in card_words:
            tags = card_tags.setdefault(cw.card_id, set())
            tags.add(ID_TAG_PREFIX + cw.word_id)
            if cw.word_id in topics:  # dangling ids have no topic
                tags.add(topics[cw.word_id])

        layout = ClozeLayout.from_header(self.HEADER)
        with open(filename, 'w', newline='') as f:
            for key, value in self.HEADER.items():
                f.write(f'#{key}:{value}\n')
            writer = csv.writer(
                f, delimiter=layout.delimiter, quotechar='"', lineterminator='\n')
            for card in cards:
                tags = ' '.join(sorted(card_tags.get(card.id, ()), key=str.lower))
                row = [''] * (layout.tags + 1)
                row[layout.guid] = card.anki_id or ''
                row[layout.notetype] = CLOZE_NOTETYPE
                row[layout.text] = f'{card.english}<br>{card.spanish}'
                row[layout.audio] = card.anki_audio
                row[layout.tags] = tags
                writer.writerow(row)


class NewCardReader:
    """Reads cards_new.csv: english, spanish, word ids (tab separated).

    Sentences use `[n word]` markup; word ids are space separated and the
    column may be omitted. Links may point at words that don't exist.
    """

    def read(self, filename: str = NEW_CARDS_FILE) -> tuple[list[Card], list[CardWord]]:
        cards: list[Card] = []
        card_words: list[CardWord] = []
        with open(filename) as f:
            for number, line in enumerate(f, 1):
                line = line.rstrip('\r\n')
                if not line.strip():
                    continue
                fields = [field.strip() for field in line.split('\t')]
                if len(fields) not in (2, 3):
                    raise ValueError(
                        f"{filename}:{number}: expected 2-3 tab-separated fields, "
                        f"got {len(fields)}")
                card = Card.from_markup(fields[0], fields[1])
                cards.append(card)
                card_words.extend(
                    CardWord(card=card, word=word_id)
                    for word_id in (fields[2].split() if len(fields) == 3 else ())
                )
        return cards, card_words


class WordsTsvReader:
    """Reads words.tsv: english, spanish, tag, word_id (tab separated)."""

    def read(self, filename: str = 'words.tsv') -> list[Word]:
        return [Word.from_tsv_line(line) for line in get_lines(filename)]


# --- Persistence -------------------------------------------------------------

DB_FILENAME = 'cards.db'


def open_database(filename: str = DB_FILENAME) -> None:
    """Bind the models to a SQLite file and create the tables if missing."""
    db.init(filename, pragmas={'foreign_keys': 1})
    db.connect(reuse_if_open=True)
    db.create_tables([Word, Card, CardWord])


def import_tsv(cards_file: str = 'cards.tsv', words_file: str = 'words.tsv') -> None:
    """Replace the database contents with the given Anki export and words file.

    All or nothing: a card linked to a word missing from `words_file` fails
    on the foreign key and leaves the database untouched.
    """
    cards, card_words = AnkiCardReader().read(cards_file)
    words = WordsTsvReader().read(words_file)
    with db.atomic():
        CardWord.delete().execute()
        Card.delete().execute()
        Word.delete().execute()
        for word in words:
            word.save(force_insert=True)
        for card in cards:
            card.save(force_insert=True)
        for card_word in card_words:
            card_word.save(force_insert=True)


def export_tsv(filename: str = 'cards.tsv') -> None:
    """Write every card in the database in the Anki export format."""
    AnkiCardWriter().write(
        list(Card.select().order_by(Card.id)),
        list(CardWord.select().order_by(CardWord.id)),
        list(Word.select()),
        filename,
    )


# --- Validation --------------------------------------------------------------

@dataclass(frozen=True)
class Issue:
    check: str
    message: str

    def __str__(self) -> str:
        return f'[{self.check}] {self.message}'


def validate_new(cards: list[Card], card_words: list[CardWord],
                 words: list[Word], saved_words: list[Word]) -> list[Issue]:
    """Check new cards/words/links (in memory) against the saved words.

    Returns every problem found; an empty list means the data is valid.
    """
    issues: list[Issue] = []
    known_ids = {w.word_id for w in words} | {w.word_id for w in saved_words}

    # Cards are unsaved, so group their links by object identity.
    links: dict[int, list[str]] = {id(card): [] for card in cards}
    for cw in card_words:
        links[id(cw.card)].append(cw.word_id)

    for card in cards:
        label = card.nice_string()
        word_ids = links[id(card)]

        if not word_ids:
            issues.append(Issue('no words', f'card has no words: {label}'))
        for word_id in word_ids:
            if word_id not in known_ids:
                issues.append(Issue(
                    'dangling link', f'unknown word id {word_id} in: {label}'))

        english = sorted(int(n) for n, _ in HIGHLIGHT_RE.findall(card.english))
        spanish = sorted(int(n) for n, _ in CLOZE_RE.findall(card.spanish))
        if english != spanish:
            issues.append(Issue(
                'cloze mismatch',
                f'english highlights {english} != spanish clozes {spanish}: {label}'))
        if len(spanish) != len(set(word_ids)):
            issues.append(Issue(
                'cloze/word count',
                f'{len(spanish)} clozes but {len(set(word_ids))} words: {label}'))

    used = {cw.word_id for cw in card_words}
    for word in words:
        if word.word_id not in used:
            issues.append(Issue(
                'dangling word',
                f'word not used by any new card: {word.word_id} {word.english} - {word.spanish}'))

    # Duplicates: same id, or same english (one english word = one spanish word).
    # Only groups that involve at least one new word are reported.
    everything = [(w, True) for w in words] + [(w, False) for w in saved_words]
    for name, key in (('id', lambda w: w.word_id),
                      ('english', lambda w: w.english.casefold())):
        groups: dict[str, list[tuple[Word, bool]]] = {}
        for word, is_new in everything:
            groups.setdefault(key(word), []).append((word, is_new))
        for value, group in groups.items():
            if len(group) > 1 and any(is_new for _, is_new in group):
                members = '; '.join(
                    f"{w.word_id} {w.english} - {w.spanish}{' (new)' if n else ''}"
                    for w, n in group)
                issues.append(Issue(f'duplicate {name}', f'{value!r}: {members}'))
    return issues


# --- Staging -----------------------------------------------------------------

class Staging:
    """New cards and words on their way into the database.

    Lifecycle: `load` -> `validate` -> (print / generate sound / export) ->
    `commit`. A successful `validate` saves the models inside an open
    transaction (the staging area), so the database already contains them for
    printing and exporting; `commit` makes that permanent, `discard` throws it
    away. Everything past `validate` requires that validation passed.
    """

    def __init__(self, cards_file: str = NEW_CARDS_FILE,
                 words_file: str = NEW_WORDS_FILE):
        self.cards_file = cards_file
        self.words_file = words_file
        self.cards: list[Card] = []
        self.card_words: list[CardWord] = []
        self.words: list[Word] = []
        self.issues: list[Issue] | None = None  # None: not validated yet
        self.staged = False

    @property
    def validated(self) -> bool:
        return self.staged and self.issues == []

    def _require_validated(self) -> None:
        if not self.validated:
            raise RuntimeError("Run validation (and get no issues) first")

    def _models(self) -> list[Model]:
        return [*self.words, *self.cards, *self.card_words]

    def load(self) -> None:
        """(Re)read the input files, dropping anything staged before."""
        self.discard()
        cards, card_words = NewCardReader().read(self.cards_file)
        words = WordsTsvReader().read(self.words_file)  # may raise: keep old state
        self.cards, self.card_words, self.words = cards, card_words, words
        self.issues = None

    def validate(self) -> list[Issue]:
        """Validate the loaded data; on success stage it in the database."""
        self.discard()
        self.issues = validate_new(
            self.cards, self.card_words, self.words, list(Word.select()))
        if not self.issues:
            self._stage()
        return self.issues

    def _stage(self) -> None:
        db.begin()
        try:
            for model in self._models():  # words and cards first, then links
                model.save()
        except Exception:
            db.rollback()
            self._forget_ids()
            self.issues = None
            raise
        self.staged = True

    def _forget_ids(self) -> None:
        for model in self._models():
            model.id = None

    def discard(self) -> None:
        """Roll back whatever is staged."""
        if self.staged:
            db.rollback()
            self._forget_ids()
            self.staged = False
        self.issues = None

    def commit(self) -> None:
        self._require_validated()
        db.commit()
        self.staged = False
        self.cards, self.card_words, self.words = [], [], []
        self.issues = None

    # -- Output (all require validation) --

    def save_views(self, dirname: str = '.') -> list[str]:
        """Write six `.view` files: sentences, words by english, words by spanish,
        each for all cards/words in the database and for the new ones only.

        Returns the filenames written.
        """
        self._require_validated()
        words = {w.word_id: w for w in Word.select()}
        links: dict[int, list[str]] = {}
        for cw in CardWord.select().order_by(CardWord.id):
            links.setdefault(cw.card_id, []).append(cw.word_id)
        all_cards = list(Card.select().order_by(Card.id))
        new_card_ids = {c.id for c in self.cards}
        new_word_ids = {w.word_id for w in self.words}

        def sentences(cards: list[Card]) -> str:
            blocks = []
            for card in cards:
                lines = [card.nice_string()]
                for word_id in links.get(card.id, ()):
                    word = words[word_id]
                    lines.append(
                        f'    {word.english} - {word.spanish}  ({word.tag or "-"}, {word_id})')
                blocks.append('\n'.join(lines))
            return '\n\n'.join(blocks) + '\n'

        def translations(subset: list[Word], by: str) -> str:
            other = 'spanish' if by == 'english' else 'english'
            ordered = sorted(subset, key=lambda w: getattr(w, by).casefold())
            width = max((len(getattr(w, by)) for w in ordered), default=0)
            return ''.join(
                f'{getattr(w, by):<{width}}  {getattr(w, other)}\n' for w in ordered)

        everyone = list(words.values())
        scopes = {
            'all': (all_cards, everyone),
            'new': ([c for c in all_cards if c.id in new_card_ids],
                    [w for w in everyone if w.word_id in new_word_ids]),
        }
        written = []
        for scope, (cards, subset) in scopes.items():
            contents = {
                f'sentences_{scope}.view': sentences(cards),
                f'words_english_{scope}.view': translations(subset, 'english'),
                f'words_spanish_{scope}.view': translations(subset, 'spanish'),
            }
            for name, text in contents.items():
                path = os.path.join(dirname, name)
                with open(path, 'w') as f:
                    f.write(text)
                written.append(path)
        return written

    def generate_sounds(self, dirname: str = AUDIO_DIR) -> tuple[int, int]:
        """Generate audio for the new cards; returns (generated, skipped)."""
        self._require_validated()
        os.makedirs(dirname, exist_ok=True)
        generated = skipped = 0
        for card in self.cards:
            if os.path.exists(os.path.join(dirname, card.audio)):
                skipped += 1
            else:
                card.generate_audio(dirname)
                generated += 1
        return generated, skipped

    def export(self, filename: str = EXPORT_FILE) -> int:
        """Export the whole database (saved + staged) in the Anki format."""
        self._require_validated()
        export_tsv(filename)
        return Card.select().count()


# --- Menu --------------------------------------------------------------------

def main(db_filename: str = DB_FILENAME) -> None:
    open_database(db_filename)
    staging = Staging()

    def load() -> None:
        staging.load()
        print(f'Loaded {len(staging.cards)} cards, {len(staging.words)} words, '
              f'{len(staging.card_words)} links.')

    def validate() -> None:
        issues = staging.validate()
        for issue in issues:
            print(' ', issue)
        print(f'{len(issues)} issue(s).' if issues else 'Valid. Staged in the database.')

    def commit() -> None:
        staging.commit()
        print('Committed. Reload to add more.')

    def sounds() -> None:
        generated, skipped = staging.generate_sounds()
        print(f'Generated {generated}, skipped {skipped} existing.')

    def views() -> None:
        print('Saved:', ', '.join(staging.save_views()))

    def export() -> None:
        print(f'Exported {staging.export()} cards to {EXPORT_FILE}.')

    actions = {
        'r': ('Reload input files', load),
        'v': ('Validate', validate),
        's': ('Save views (.view files)', views),
        'a': ('Generate sound', sounds),
        'c': ('Commit to database', commit),
        'x': ('Export to Anki format', export),
        'q': ('Quit (discards uncommitted data)', None),
    }

    try:
        try:
            load()
        except (ValueError, OSError) as e:
            print(f'Error: {e}')
        while True:
            print()
            for key, (label, _) in actions.items():
                print(f'  {key}) {label}')
            choice = input('> ').strip().lower()
            if choice == 'q':
                break
            if choice not in actions:
                continue
            try:
                actions[choice][1]()
            except (RuntimeError, ValueError, OSError) as e:
                print(f'Error: {e}')
    except (EOFError, KeyboardInterrupt):
        print()
    finally:
        staging.discard()
        db.close()


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['init']:  # (re)build the database from cards.tsv + words.tsv
        open_database()
        import_tsv()
    else:
        main()
