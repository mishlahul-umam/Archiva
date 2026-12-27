import re
from collections import Counter
from datetime import date

# --- Local AI Implementation (Dependency-Free) ---

# The analysis blocks the whole API while it runs, so only the start of a very long text is read.
MAX_ANALYSIS_CHARS = 200_000

SHORT_TEXT = 200  # characters: a shorter text is its own summary
MAX_SENTENCE = 200
MAX_SUMMARY = 400
# Shorter sentences are scored as if they had this many words. Otherwise a one-word line,
# such as a heading or a product name, would beat every full sentence.
MIN_SCORED_WORDS = 10

WORD = re.compile(r"\b[^\W\d_]{4,}\b")

# A line break ends a sentence, unless the next line goes on in lowercase: PDF text is wrapped.
LINE_END = re.compile(r"\n(?![^\S\n]*[a-z])")
SENTENCE_END = re.compile(r"(?<!\w\.\w.)(?<![A-Z][a-z]\.)(?<=\.|\?)\s")

# The lookbehind keeps the search linear: without it, every position of a long run of letters
# would be tried as the start of an address.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

AMOUNT = re.compile(
    r"(?P<currency>(?<![a-z])(?:rp\.?|idr|usd)|[$€£])[^\S\n]*(?P<number>\d+(?:[.,]\d+)*)",
    re.IGNORECASE,
)

# What follows a word that labels an amount: "Total Rp 5.000", "TUNAI : 50.000", "Total .... $9.90"
AMOUNT_AFTER_LABEL = r"\W{0,40}(?:(?:rp|idr|usd)\W{0,5})?\d"

MONTHS = {
    name: number
    for number, names in enumerate([
        "jan januari january",
        "feb februari pebruari february",
        "mar maret march",
        "apr april",
        "mei may",
        "jun juni june",
        "jul juli july",
        "agu agt ags agustus aug august",
        "sep sept september",
        "okt oktober oct october",
        "nov november nopember",
        "des desember dec december",
    ], start=1)
    for name in names.split()
}
MONTH = "|".join(MONTHS)
DATES = [re.compile(pattern, re.IGNORECASE) for pattern in (
    # 10.01.2023, 10-01-2023, 10/01/2023 or 10/01/23, but not the end of a longer number
    r"(?<!\d)(?<!\d[./])(?P<day>\d{1,2})(?P<separator>[./-])(?P<month>\d{1,2})(?P=separator)"
    r"(?P<year>\d{4}|(?<=/)\d{2})(?!\d)",
    # 2023-01-10. The month range is part of the pattern, so that 2023-25-12 is not read day first
    r"(?<!\d)(?P<year>\d{4})-(?P<month>0[1-9]|1[0-2])-(?P<day>\d{2})(?!\d)",
    # 27 Desember 2026, 27-Dec-2026
    rf"(?<!\d)(?P<day>\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?P<month>{MONTH})\b\.?[\s,-]+(?P<year>\d{{4}})(?!\d)",
    # Dec 27, 2026
    rf"\b(?P<month>{MONTH})\b\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})(?!\d)",
)]

# People are recognized only after a title or a label, and on the same line.
GAP = r"[^\S\n]"
# "Ms" is case-sensitive ("MS Word", "20 ms"). "Bapak" and "Ibu" are not abbreviations: a period
# after them ends the sentence.
TITLE = r"(?:(?:(?i:mrs?|dr|prof|bpk|sdri?|yth)|Ms)\b\.?|(?i:bapak|ibu)\b)"
# "Yth. Bapak Prof. Dr. Ir. H. ...". Limited, because an endless chain would make the search slow.
TITLES = rf"{TITLE}(?:{GAP}*(?:{TITLE}|(?:Drs|Dra|Ir|Hj?)\.)){{0,5}}"
# A capitalized word or an initial, but not the next title or the next label ("Date:")
NAME_WORD = rf"(?!{TITLE})[A-Z](?:\.|(?:[^\W\d_]|-|['’](?!s\b))+(?<=[^\W\d_])(?!\w|\s*:))"
NAME = re.compile(rf"""
    # Titles that do not introduce a person: matched first, without a name
    \b(?i:jln?|jalan)\b\.?{GAP}*{TITLES}                       # a street, "Jl. Dr. Sutomo"
    | \b(?i:ibu{GAP}+kota)\b                                   # a capital city
    | \bMs\.?{GAP}+(?:Word|Excel|Office|Power{GAP}?Point)\b    # software
    # The label must be only "Name:", not "Product Name:". "Bapak/Ibu" addresses anybody.
    | (?:(?<![^\W\d_]{GAP})\b(?i:name|nama){GAP}*:|(?<![\w/-]){TITLES})
      {GAP}*({NAME_WORD}(?:{GAP}+{NAME_WORD}){{0,2}})
""", re.VERBOSE)


def truncate(text, limit):
    """Cut the text after a whole word, so that it fits in the limit with an ellipsis."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0][:limit - 1] + "…"


def parse_amount(number):
    """Return the value of a number such as "50.000.000", "1.200.000,50" or "1,200.50".

    The last separator marks the decimals if both kinds are present, or if it is not followed
    by exactly 3 digits. A lone zero before it ("0.125") cannot start a thousands group either.
    """
    whole, separator, last_group = number.replace(",", ".").rpartition(".")
    both_kinds = "." in number and "," in number
    if separator and (both_kinds or len(last_group) != 3 or whole == "0"):
        return float(f"{whole.replace('.', '')}.{last_group}")
    return float((whole + last_group).replace(".", ""))


def is_date(year, month, day):
    try:
        return 1900 <= date(year, month, day).year <= 2100
    except ValueError:
        return False


class LocalAI:
    def __init__(self):
        self.stopwords = {
            "the", "is", "at", "which", "on", "and", "a", "an", "in", "to", "of", "for", "it", "with", "as", "by", 
            "that", "this", "from", "be", "or", "are", "was", "were", "but", "not", "have", "has", "had", "can", 
            "could", "would", "should", "will", "may", "might", "must", "do", "does", "did", "i", "you", "he", 
            "she", "we", "they", "me", "him", "her", "us", "them", "my", "your", "his", "its", "our", "their",
            "yang", "di", "dan", "itu", "dengan", "untuk", "tidak", "ini", "dari", "dalam", "akan", "pada", "juga",
            "saya", "anda", "dia", "mereka", "kita", "kami", "bisa", "ada", "adalah", "yaitu", "ke", "karena",
            "atau", "oleh", "para", "telah", "sudah", "dapat", "harus", "setiap", "antara", "sebagai", "terhadap",
            "serta", "agar", "namun", "hanya", "lebih", "setelah", "sebelum", "kepada", "jika", "bila", "tetapi",
            "tapi", "sehingga", "maka", "ketika", "saat", "sedang", "masih", "belum", "bukan", "jangan", "secara",
            "seperti", "tersebut", "bahwa", "hingga", "sampai", "selama", "sejak", "tanpa", "melalui", "maupun",
            "bagi", "lain", "lainnya", "beberapa", "semua", "seluruh", "sangat", "paling", "lagi", "apabila",
            "yakni", "ialah", "merupakan", "menjadi", "tentang", "mengenai", "atas", "kalau", "walaupun",
            "meskipun", "supaya", "demikian", "kemudian", "selain", "sementara", "berdasarkan", "masing"
        }
        
        # Whole words or phrases. "subtotal" and "total" are on invoices and on receipts, so they
        # count for both and never decide between the two. "untuk pembayaran" must be a label with
        # a colon, as on a kuitansi: invoices say "untuk pembayaran, silakan transfer ke ...".
        self.doc_types = {
            "Invoice": ["invoice", "faktur", "tagihan", "bill to", "due date", "amount due", "balance due",
                        "total due", "payment terms", "jatuh tempo", "subtotal", "total"],
            "Receipt": ["struk", "receipt", "kuitansi", "kwitansi", "telah terima dari", "sudah terima dari",
                        "uang sejumlah", "untuk pembayaran(?= ?:)", "kasir", "tunai", "kembali", "kembalian",
                        "bayar", "terima kasih", "thank you", "subtotal", "total"],
            "Contract": ["agreement", "contract", "by and between", "parties", "witnesseth", "hereinafter",
                         "perjanjian", "kontrak", "para pihak", "pihak pertama", "pihak kedua"],
            "Resume": ["resume", "curriculum vitae", "daftar riwayat hidup", "experience", "education", "skills",
                       "pengalaman", "pendidikan", "keahlian"],
            "Report": ["report", "executive summary", "introduction", "analysis", "findings", "conclusion",
                       "laporan", "pendahuluan", "analisis", "kesimpulan"],
            "Letter": ["dear", "sincerely", "regards", "letter", "memo", "kepada yth", "perihal", "dengan hormat",
                       "hormat kami", "hormat saya", "salam"]
        }
        # Everyday words ("kembali" also means "again"): they count only as the label of an amount
        self.amount_labels = {"subtotal", "total", "tunai", "kembali", "bayar"}

    def get_keywords(self, text):
        """Words that carry meaning: letters only, longer than 3, not stopwords."""
        return [word for word in WORD.findall(text.lower()) if word not in self.stopwords]

    def get_sentences(self, text):
        lines = [" ".join(line.split()) for line in LINE_END.split(text)]
        return [sentence for line in lines for sentence in SENTENCE_END.split(line) if sentence]

    def summarize(self, text, num_sentences=3):
        if len(text) < SHORT_TEXT:
            return text

        word_freq = Counter(self.get_keywords(text))

        def score(sentence):
            total = sum(word_freq[word] for word in self.get_keywords(sentence))
            return total / max(len(sentence.split()), MIN_SCORED_WORDS)

        # The best sentences, in the order of the text
        sentences = list(dict.fromkeys(self.get_sentences(text)))
        best = sorted(sentences, key=score, reverse=True)[:num_sentences]
        summary = " ".join(truncate(sentence, MAX_SENTENCE) for sentence in sentences if sentence in best)
        return truncate(summary, MAX_SUMMARY)

    def has_keyword(self, keyword, text):
        label = AMOUNT_AFTER_LABEL if keyword in self.amount_labels else ""
        return re.search(rf"\b{keyword}\b{label}", text) is not None

    def classify(self, text):
        text = " ".join(text.lower().split())
        hits = Counter({
            doc_type: sum(self.has_keyword(keyword, text) for keyword in keywords)
            for doc_type, keywords in self.doc_types.items()
        })
        (best_type, best), (_, second) = hits.most_common(2)
        return best_type if best >= 2 and best > second else "Unknown"

    def extract_dates(self, text):
        dates = []
        for pattern in DATES:
            for match in pattern.finditer(text):
                day, month, year = match.group("day", "month", "year")
                day = int(day)
                month = MONTHS.get(month.lower()) or int(month)
                year = int(year) if len(year) == 4 else 2000 + int(year)
                # Day first, or month first when only that order is valid (12/25/2023)
                if is_date(year, month, day) or is_date(year, day, month):
                    dates.append(" ".join(match.group().split()))
        return list(dict.fromkeys(dates))

    def extract_amounts(self, text):
        """The three largest amounts, each one once even if it is written in several ways."""
        amounts = {}
        for match in AMOUNT.finditer(text):
            currency = match["currency"].upper().rstrip(".")
            amounts.setdefault((parse_amount(match["number"]), currency), " ".join(match.group().split()))
        largest = sorted(amounts, key=lambda amount: amount[0], reverse=True)[:3]
        return [amounts[amount] for amount in largest]

    def extract_names(self, text):
        names = [name for name in NAME.findall(text) if name]
        return list(dict.fromkeys(names))[:5]

    def extract_emails(self, text):
        return EMAIL.findall(text)

    def extract_entities(self, text):
        entities = (self.extract_emails(text) + self.extract_dates(text) + self.extract_amounts(text)
                    + self.extract_names(text))
        return list(dict.fromkeys(entities)) # Unique

    def generate_tags(self, text):
        # TF-IDF style keyword extraction (simplified)
        return [word for word, _ in Counter(self.get_keywords(text)).most_common(5)]

# Initialize global instance
local_ai = LocalAI()

async def extract_metadata(text: str) -> dict:
    """
    Extract metadata using purely local Python logic (No external API).
    """
    if not text:
        return {
            "document_type": "Unknown",
            "tags": [],
            "entities": [],
            "summary": ""
        }
        
    # Run analysis
    text = text[:MAX_ANALYSIS_CHARS]
    doc_type = local_ai.classify(text)
    summary = local_ai.summarize(text)
    entities = local_ai.extract_entities(text)
    tags = local_ai.generate_tags(text)
    
    # Document type first, without repeating it
    if doc_type != "Unknown":
        type_tag = doc_type.lower()
        tags = [type_tag] + [tag for tag in tags if tag != type_tag]

    return {
        "document_type": doc_type,
        "summary": summary,
        "tags": tags,
        "entities": entities
    }
