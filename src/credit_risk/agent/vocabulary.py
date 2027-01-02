"""The accounting words of the notes for the words of an analyst's question.

An analyst asks about "les actionnaires et les filiales"; the notes say "parties liées". The
search then ranks other notes first, and a small LLM answers that nothing is mentioned. The
code adds the words: many for the search, only the name of the note for the LLM, which
could copy a longer list ("hypothèques, nantissements") as if the document said it.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Topic:
    asked: str  # what an analyst writes, in French or in English
    name: str  # the note's name, given to the LLM
    searched: str  # its usual words, given to the search only
    fields: tuple[str, ...] = ()  # the figures of the statements that answer it too
    remark: str = ""  # how to read this note, given to the LLM: accounting, never an answer
    headings: str = ""  # the notes with this heading are always given
    lines: str = ""  # the lines of the statements and notes with these words are always given


TOPICS = [
    Topic(
        r"\bdoit\b.*\bbanques?|dettes? (?:bancaires?|financi)|endettement|emprunt"
        r"|crédits? bancaires?|échéancier|calendrier|\bow(?:e|es|ed)\b|\bloans?\b|borrowing",
        "emprunts et concours bancaires",
        "emprunts bancaires, échéances à plus d'un an et à moins d'un an, concours bancaires",
        ("long_term_borrowings", "bank_overdrafts_and_other_financial_liabilities"),
        "Le poste Emprunts du bilan est la part à plus d'un an et peut contenir des dettes qui "
        "ne sont pas dues aux banques (État, CNSS, leasing) : la note le détaille. La part à "
        "moins d'un an est dans le poste « Concours bancaires et autres passifs financiers », "
        "plus large que les seuls concours bancaires.",
        headings=r"emprunts|concours bancaires|passifs financiers",
        lines=r"moins d.un\s+an\b",
    ),
    Topic(
        r"(?:principaux|quels sont les|qui sont les).*actionnaires|actionnariat"
        r"|(?:répartition|structure) du capital|main shareholders",
        "structure du capital",
        "capital social réparti entre les actionnaires, nombre d'actions, pourcentage",
    ),
    Topic(
        r"dividendes?|dividend",
        "capitaux propres et affectation du résultat",
        "distribution de dividendes, affectation du résultat, capitaux propres",
        remark="Les dividendes à recevoir ou encaissés viennent des filiales : ce ne sont pas "
        "ceux que la société distribue à ses actionnaires. Une distribution est une sortie : "
        "elle peut être imprimée en négatif.",
        lines=r"(?:distribu|vers[ée]).*dividende|dividendes?.*(?:distribu|vers[ée])",
    ),
    Topic(
        r"charges? financi|intérêts|financial (?:charges|expenses)",
        "charges financières nettes",
        "charges financières nettes, intérêts des emprunts",
    ),
    Topic(
        r"continuité d.exploitation|going concern",
        "continuité d'exploitation",
        "continuité d'exploitation, pertes, capitaux propres négatifs",
    ),
    Topic(
        r"(?:opérations?|transactions?|soldes?|prêts?|avances?).*\bactionnaires?|filiales?|administrateurs?|dirigeants?"
        r"|sociétés? du groupe|parties? liées?|shareholder|subsidiar|related part",
        "parties liées (actionnaires, dirigeants et sociétés du groupe)",
        "parties liées, transactions et soldes avec les sociétés du groupe",
    ),
    Topic(
        r"garanti|protections?|sûretés?|hypoth|nantissement|caution|engagements?|guarantee"
        r"|collateral",
        "engagements hors bilan",
        "engagements hors bilan, garanties données, hypothèques, nantissements, cautions",
        remark="Un engagement donné est accordé par la société ; un engagement reçu lui est "
        "accordé par d'autres : ne les mélange pas. « Néant » veut dire aucun. Les effets "
        "escomptés ne sont pas une garantie. Nomme qui a reçu les garanties "
        "données, et qui a donné les garanties reçues.",
        headings=r"engagements?\b|hors bilan",
    ),
    Topic(
        r"après (?:la )?(?:fin|clôture)|postérieur|depuis la clôture|subsequent"
        r"|after the (?:year|period|closing)",
        "événements postérieurs à la clôture (décisions d'assemblée générale comprises)",
        "événements postérieurs à la date de clôture",
        remark="Une décision d'assemblée générale est un événement : décris-la. Si la note dit "
        "que les états financiers ne reflètent pas les événements postérieurs, réponds que le "
        "document ne précise pas s'il y en a eu.",
        headings=r"post[ée]rieur",
    ),
    Topic(
        r"fonds apportés|(?:évolu|vari|mouvement).*capitaux propres|réserves?\b",
        "capitaux propres",
        "capitaux propres, capital social, réserves, résultats reportés, dividendes",
    ),
    Topic(
        r"\bstocks?\b|matières premières|marchandises|inventor",
        "stocks",
        "stocks, règles d'évaluation, provisions pour dépréciation des stocks",
        remark="La provision constituée est le montant déduit du total brut des stocks ; la "
        "dotation est seulement ce qui y a été ajouté dans l'année.",
        headings=r"(?<!variation des )(?<!variation de )\bstocks?\b",
        lines=r"provisions?\b.*\bstocks?\b",
    ),
    Topic(
        r"clients?\b|créances|impayés|receivable",
        "clients et comptes rattachés",
        "clients et comptes rattachés, créances douteuses, provisions",
    ),
    Topic(
        r"litiges?|procès|tribuna|contentieux|litigation",
        "provisions pour risques et charges",
        "provisions pour risques et charges, litiges",
        lines=r"litige|contentieux|contr[ôo]le fiscal|redressement fiscal|action (?:p[ée]nale|en "
        r"justice)|proc[èe]s\b(?!-)",
    ),
    Topic(
        r"leasing|crédit[- ]bail",
        "contrats de location financement",
        "contrats de location financement, leasing",
    ),
    Topic(
        r"impôts?|fiscal|\btax",
        "impôts et taxes",
        "impôt sur les sociétés, contrôle fiscal, État, impôts et taxes",
    ),
]
MAX_TOPICS = 2  # a question on everything needs no added words


def topics_of(question: str) -> list[Topic]:
    """The topics of the question; none when there are too many to help."""
    found = [topic for topic in TOPICS if re.search(topic.asked, question, re.IGNORECASE)]
    return found if len(found) <= MAX_TOPICS else []


def for_the_search(question: str) -> str:
    return " ".join([question, *(topic.searched for topic in topics_of(question))])


def for_the_llm(question: str) -> str:
    topics = topics_of(question)
    if not topics:
        return question
    names = " ; ".join(topic.name for topic in topics)
    remarks = "".join(f"\n({topic.remark})" for topic in topics if topic.remark)
    return f"{question}\n(Notes concernées : {names}.){remarks}"
