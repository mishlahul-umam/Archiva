"""Rule-based analysis: document type, tags, entities and summary."""
import asyncio
import time

import pytest

from services.ai_service import extract_metadata, local_ai, parse_amount

RECEIPT = """TOKO ABANG
GROSIR SEMBAKO DAN BERAS
Jl. Rorojonggrang Raya B1 No.13 Kel. Melong - Cimahi
No. Struk : 211 10.01.2023-10:11:07
Beras
4.000 Kg X 12.500 Rp. 50.000.000
Minyak Goreng
1600 Kg X 27.500 Rp. 44.000.000
Gula Pasir
1600 Kg X 15.000 Rp. 24.000.000
The Celup Isi 25
800 Box X 7.500 Rp. 6.000.000
Mie Instan
8.000 Pcs X 3.000 Rp. 24.000.000
Susu Kaleng
1600 Klg X 14.000 Rp. 22.400.000
Sarden
1600 Klg X 14.000 Rp. 22.400.000
Kardus Packing
800 Pcs X 9.000 Rp. 7.800.000
Subtotal Rp. 200.000.000
Bayar Rp. 200.000.000
Kembali Rp. 0
TERIMA KASIH
ATAS KUNJUNGAN ANDA"""

INVOICE = """INVOICE
Invoice No: INV-2026-014
Bill to: Acme Trading Ltd
Due date: 27 January 2027
Website maintenance 1 x $1,200.50
Subtotal $1,200.50
Amount due: $1,200.50"""

UNRELATED_PARAGRAPH = (
    "The link between rainfall and river levels has interested farmers for centuries. Since the "
    "introduction of automatic gauges, villages along the valley have measured the water every hour, "
    "and the numbers show how quickly a storm in the hills reaches the plains. Older residents still "
    "read the sky, the wind and the colour of the water, and their guesses are often close to what "
    "the instruments say a few hours later."
)


def analyze(text):
    return asyncio.run(extract_metadata(text))


def seconds(function, text):
    start = time.perf_counter()
    function(text)
    return time.perf_counter() - start


# --- whole documents ---

def test_receipt():
    result = analyze(RECEIPT)

    assert result["document_type"] == "Receipt"

    assert result["tags"][0] == "receipt"
    assert all(tag.isalpha() for tag in result["tags"])
    assert local_ai.stopwords.isdisjoint(result["tags"])

    # The date and the three largest amounts. No "p.", and no product names such as "Gula Pasir".
    assert result["entities"] == ["10.01.2023", "Rp. 200.000.000", "Rp. 50.000.000", "Rp. 44.000.000"]

    assert 0 < len(result["summary"]) <= 400


def test_invoice():
    result = analyze(INVOICE)
    assert result["document_type"] == "Invoice"
    assert result["tags"][0] == "invoice"
    assert result["tags"].count("invoice") == 1  # also the most frequent word of the text


def test_unrelated_text_has_no_type():
    result = analyze(UNRELATED_PARAGRAPH)
    assert result["document_type"] == "Unknown"
    assert "unknown" not in result["tags"]


def test_empty_text():
    assert analyze("") == {"document_type": "Unknown", "summary": "", "tags": [], "entities": []}


def test_entities_are_emails_dates_amounts_and_names():
    text = "Nama: Budi Santoso, budi@example.com, 5 Mei 2026, Rp 6.000"
    assert analyze(text)["entities"] == ["budi@example.com", "5 Mei 2026", "Rp 6.000", "Budi Santoso"]


# --- running time: the analysis blocks the API while it runs ---

@pytest.mark.parametrize("unit", ["a", "1", ".", "@", "a@", "Rp ", "Yth. ", "\n", " "])
@pytest.mark.parametrize("rule", [
    local_ai.classify,
    local_ai.summarize,
    local_ai.extract_emails,
    local_ai.extract_dates,
    local_ai.extract_amounts,
    local_ai.extract_names,
    local_ai.generate_tags,
], ids=lambda rule: rule.__name__)
def test_no_rule_is_slow_on_hostile_text(rule, unit):
    # A rule with quadratic running time already fails at the first size: seconds, not minutes
    for size in (40_000, 200_000):
        assert seconds(rule, (unit * size)[:size]) < 2


def test_a_very_long_text_is_not_slow():
    text = (RECEIPT * 10_000)[:5_000_000]
    assert len(text) == 5_000_000
    assert seconds(analyze, text) < 2


def test_only_the_first_200_000_characters_are_analyzed():
    assert analyze("budi@example.com".rjust(200_000))["entities"] == ["budi@example.com"]
    assert analyze(" " * 200_000 + INVOICE) == {
        "document_type": "Unknown", "summary": "", "tags": [], "entities": []
    }


# --- document type ---

@pytest.mark.parametrize("text, expected", [
    ("Struk belanja. Tunai 50.000, kembalian 5.000", "Receipt"),
    ("RECEIPT. Subtotal 9.00, total 9.90. Thank you", "Receipt"),
    ("Kuitansi. Telah terima dari Budi", "Receipt"),
    ("Kwitansi. Sudah terima dari Budi", "Receipt"),
    ("Uang sejumlah Rp 50.000. Untuk pembayaran: parkir", "Receipt"),
    ("Uang sejumlah Rp 50.000. Untuk pembayaran : parkir", "Receipt"),
    ("Faktur penjualan, jatuh tempo 10 Mei 2026", "Invoice"),
    ("This Agreement is made by and\nbetween Acme Ltd and Budi Santoso", "Contract"),
    ("SURAT PERJANJIAN. Pihak Pertama menyewakan rumah", "Contract"),
    ("CURRICULUM VITAE. Work experience: teacher. Education: Bandung", "Resume"),
    ("DAFTAR RIWAYAT HIDUP. Pendidikan: SMA. Pengalaman kerja: kasir", "Resume"),
    ("Annual report. Introduction, analysis, conclusion", "Report"),
    ("Laporan penelitian. Pendahuluan, kesimpulan", "Report"),
    ("Dear Mr. Smith, thank you for your visit. Sincerely, Jane", "Letter"),
    ("Kepada Yth. Bapak Budi. Dengan hormat, terima kasih atas bantuannya", "Letter"),
    # Receipt words in other documents: totals and thanks on an invoice, everyday words in a text
    ("Faktur, jatuh tempo 12/01/2027. Subtotal Rp 520.000. Total: Rp 577.200. Terima kasih", "Invoice"),
    ("Invoice, due date 4 April 2026. Total $900.00. Thank you!", "Invoice"),
    ("Dear Ms. Lee, thank you. We will send the total amount of 20 boxes. Regards", "Letter"),
    ("Perjanjian sewa. Pihak Kedua membayar total sewa secara tunai dan tidak meminta kembali", "Contract"),
    ("Laporan kegiatan. Kesimpulan: total peserta naik, acara diadakan kembali. Terima kasih", "Report"),
])
def test_each_type_is_recognized(text, expected):
    assert local_ai.classify(text) == expected


@pytest.mark.parametrize("text", [
    "Please find the invoice in the attachment",                    # one keyword is not enough
    "Invoice, invoice and invoice again",                           # nor is the same one repeated
    "Dear Sir, the invoice and its due date. Regards",              # Invoice 2, Letter 2: a tie
    "Subtotal $10.00, total $11.00",                                # on receipts and on invoices
    "Banjir kembali melanda desa. Total rumah yang terendam mencapai seratus unit",
    "Contractors reported that invoices, totals and subtotals rose",  # keywords only inside words
])
def test_weak_or_ambiguous_evidence_gives_no_type(text):
    assert local_ai.classify(text) == "Unknown"


# --- tags ---

def test_tags_are_words_made_of_letters_only():
    assert local_ai.generate_tags("Beras 1600 24.000.000 abc123 B1 No.13 beras_putih Kg Klg beras") == ["beras"]


def test_indonesian_function_words_are_not_tags():
    text = (
        "atau oleh para telah sudah dapat harus setiap antara sebagai terhadap serta agar namun hanya "
        "lebih setelah sebelum kepada jika bila tetapi sehingga ketika bahwa tersebut seperti secara gudang"
    )
    assert local_ai.generate_tags(text) == ["gudang"]


# --- emails ---

@pytest.mark.parametrize("text, expected", [
    ("Write to budi@example.com.", ["budi@example.com"]),
    ("Write to budi@example.com, or call us", ["budi@example.com"]),
    ("budi@example.com...", ["budi@example.com"]),
    ("first.last+tag@mail.co.id", ["first.last+tag@mail.co.id"]),
    ("<budi@example.com>; siti_n@kantor-pusat.example.com", ["budi@example.com", "siti_n@kantor-pusat.example.com"]),
    # The domain needs a dot, with something after it
    ("budi@localhost", []),
    ("budi@example.", []),
    ("Follow @example.com", []),
])
def test_extract_emails(text, expected):
    assert local_ai.extract_emails(text) == expected


# --- amounts ---

@pytest.mark.parametrize("number, value", [
    ("500", 500),
    ("6.000", 6_000),
    ("50.000.000", 50_000_000),
    ("1,200,000", 1_200_000),
    ("1.200.000,50", 1_200_000.5),
    ("1,200.50", 1_200.5),
    ("1.200,500", 1_200.5),  # both separators: the last one marks the decimals
    ("12.50", 12.5),
    ("12,5", 12.5),
    ("0.125", 0.125),        # no thousands group can follow a lone zero
])
def test_parse_amount(number, value):
    assert parse_amount(number) == value


@pytest.mark.parametrize("text, expected", [
    ("Rp. 50.000.000", ["Rp. 50.000.000"]),
    ("Rp 6.000", ["Rp 6.000"]),
    ("Rp50.000", ["Rp50.000"]),
    ("TOTAL RP 75.000", ["RP 75.000"]),
    ("12.500Rp.   50.000", ["Rp. 50.000"]),
    ("IDR 1.200.000,50", ["IDR 1.200.000,50"]),
    ("$1,200.50", ["$1,200.50"]),
    ("USD 99, €20 or £5", ["USD 99", "€20", "£5"]),
    ("The price is Rp. 200.000.000.", ["Rp. 200.000.000"]),
    ("Rp 15.000,-", ["Rp 15.000"]),
    # The three largest, by value: as text, "900" would come first
    ("Rp 900 Rp 6.000 Rp 1.200.000,50 Rp 75.000", ["Rp 1.200.000,50", "Rp 75.000", "Rp 6.000"]),
    ("Rp. 5.000, Rp 5.000 and Rp. 5.000", ["Rp. 5.000"]),
    # Not amounts
    ("help.", []),
    ("See p. 12 and R. 5", []),
    ("Rp. -", []),
    ("Acme Corp. 500", []),
    ("50.000.000", []),
])
def test_extract_amounts(text, expected):
    assert local_ai.extract_amounts(text) == expected


# --- dates ---

@pytest.mark.parametrize("text, expected", [
    ("10.01.2023-10:11:07", ["10.01.2023"]),
    ("10-01-2023", ["10-01-2023"]),
    ("10/01/2023", ["10/01/2023"]),
    ("10/01/23", ["10/01/23"]),
    ("12/25/2023", ["12/25/2023"]),  # only valid with the month first
    ("2023-01-10T08:00", ["2023-01-10"]),
    ("01/01/2023-31/01/2023", ["01/01/2023", "31/01/2023"]),
    ("Cimahi, 27 Desember 2026", ["27 Desember 2026"]),
    ("5 MEI 2026 dan 17 Agt 2026", ["5 MEI 2026", "17 Agt 2026"]),
    ("Dec 27, 2026", ["Dec 27, 2026"]),
    ("on December 27th,\n2026", ["December 27th, 2026"]),
    ("29.02.2024", ["29.02.2024"]),
    # Impossible dates
    ("29.02.2023", []),
    ("13/13/2023", []),
    ("2023-13-01", []),
    ("2023-25-12", []),
    ("30 Februari 2026", []),
    ("10.01.1899", []),
    ("10.01.2101", []),
    # Not dates
    ("50.000.000", []),
    ("Rp. 10.000.000 atau Rp 1.200.000,50", []),
    ("Ref 1.10.01.2023", []),
    ("Desember 2026", []),
    ("5 Mayor 2026", []),
])
def test_extract_dates(text, expected):
    assert local_ai.extract_dates(text) == expected


# --- names ---

@pytest.mark.parametrize("text, expected", [
    ("Mr. John Smith signed", ["John Smith"]),
    ("Mrs Jane Doe and Ms. Ann Lee", ["Jane Doe", "Ann Lee"]),
    ("Prof. Dr. Siti Nurbaya, M.Sc", ["Siti Nurbaya"]),
    ("Kepada Yth. Bapak Budi Santoso", ["Budi Santoso"]),
    ("Bpk. Andi, Ibu Rina, Sdr. Joko dan Sdri. Dewi", ["Andi", "Rina", "Joko", "Dewi"]),
    ("Bapak Drs. H. Ahmad Yani", ["Ahmad Yani"]),
    ("Yth. Bapak Prof. Dr. Ir. H. Ahmad Yani", ["Ahmad Yani"]),
    ("Mr. John F. Kennedy", ["John F. Kennedy"]),
    ("Bapak Ma'ruf Amin, Mr. O'Brien's car", ["Ma'ruf Amin", "O'Brien"]),
    ("Ibu Siti Nur Aisyah Putri", ["Siti Nur Aisyah"]),  # at most three words
    ("Name: John Smith Date: 5 May 2026", ["John Smith"]),
    ("Nama : BUDI SANTOSO\nAlamat : Cimahi", ["BUDI SANTOSO"]),
    ("Mr. John Smith\nSales Manager", ["John Smith"]),
    ("Dr. Andi met Dr. Andi", ["Andi"]),
    # Capitalized words without a title or label
    ("Gula Pasir", []),
    ("Dengan Minyak Goreng dan Mie Instan", []),
    # A title or label that does not introduce a person
    ("Atas perhatian Bapak/Ibu Pelanggan", []),
    ("Terima kasih kepada Ibu. Demikian surat ini", []),
    ("Jl. Prof. Dr. Satrio No. 5", []),
    ("Ibu Kota Jakarta", []),
    ("Ms. Word, Ms. Excel, MS Office, 20 ms Latency", []),
    ("Nama Barang: Gula Pasir", []),
    ("Product Name: Super Soap", []),
    ("Nama:\nTanggal Lahir: 5 Mei 1990", []),
    ("Name: N/A", []),
])
def test_extract_names(text, expected):
    assert local_ai.extract_names(text) == expected


# --- summary ---

FLOOD_SENTENCES = [
    "The flood budget pays for the flood wall and for the flood pumps.",
    "The flood wall protects the market, and the flood pumps protect the school.",
    "Without the flood budget there is no flood wall and there are no flood pumps.",
]


def test_short_text_is_its_own_summary():
    assert local_ai.summarize("Rapat ditunda.\nTerima kasih.") == "Rapat ditunda.\nTerima kasih."


def test_one_very_long_sentence_is_cut_at_a_word():
    summary = local_ai.summarize("panjang " * 375)
    assert len(summary) <= 400
    assert summary.endswith("panjang…")


def test_long_sentences_are_cut_and_the_summary_stays_within_400_characters():
    text = " ".join(f"{start} {'lorem ipsum ' * 25}dolor." for start in ("Alpha", "Bravo", "Charlie"))
    summary = local_ai.summarize(text)
    assert len(summary) <= 400
    assert summary.endswith("…")
    assert len(summary.split("Bravo")[0].strip()) <= 200


def test_text_without_spaces_is_cut_too():
    assert local_ai.summarize("a" * 3000) == "a" * 199 + "…"


def test_long_sentences_have_no_advantage():
    long_sentence = (
        "Meanwhile several visitors admired paintings, sculptures, photographs, carpets, lanterns, "
        "ceramics, baskets, kites, puppets, masks, drums, flutes, violins, novels, poems, maps, "
        "stamps, coins, medals, clocks, mirrors and curtains inside another building downtown."
    )
    text = " ".join([long_sentence, *FLOOD_SENTENCES])
    assert local_ai.summarize(text) == " ".join(FLOOD_SENTENCES)


def test_one_word_lines_have_no_advantage():
    text = "\n".join(["Flood", *FLOOD_SENTENCES])
    assert local_ai.summarize(text) == " ".join(FLOOD_SENTENCES)


def test_lines_are_separate_sentences_unless_the_sentence_continues():
    text = "Notulen Rapat\nRencana kerja disetujui oleh semua\npeserta   rapat.\nPenutup"
    assert local_ai.get_sentences(text) == [
        "Notulen Rapat",
        "Rencana kerja disetujui oleh semua peserta rapat.",
        "Penutup",
    ]
