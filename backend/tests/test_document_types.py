"""Regression set for the document type: short documents like the ones that people upload."""
import pytest

from services.ai_service import local_ai


def test_kuitansi_is_a_receipt():
    assert local_ai.classify("""KUITANSI
No. 023
Telah terima dari: PT Maju Jaya
Uang sejumlah: Lima juta rupiah
Untuk pembayaran: sewa kantor bulan Januari
Rp. 5.000.000
Jakarta, 10 Januari 2026""") == "Receipt"


@pytest.mark.parametrize("expected, text", [
    pytest.param("Invoice", """INVOICE
Harbour Web Studio, 12 Quay Street, Bristol
Invoice number: HW-0387
Bill to: Penrose Bakery
Due date: 14 March 2026
Hosting, 12 months   £180.00
Domain renewal        £14.00
Total                £194.00""", id="invoice for web hosting"),

    pytest.param("Invoice", """Invoice 2026-118
Green Thumb Gardening
Payment terms: 30 days
Lawn care, June      $120.00
Hedge trimming        $85.00
Amount due           $205.00
We send a receipt once the payment arrives. Thank you for your business!""", id="invoice that mentions a receipt"),

    pytest.param("Invoice", """FAKTUR PENJUALAN
CV Sumber Rejeki
Kepada: Toko Melati, Bandung
Jatuh tempo: 28 Februari 2026
Kertas A4      20 rim x 52.000   1.040.000
Tinta printer   5 btl x 85.000     425.000
Subtotal Rp 1.465.000
PPN 11% Rp 161.150
Total Rp 1.626.150""", id="faktur for office supplies"),

    pytest.param("Invoice", """INVOICE JASA SERVIS AC
Kepada: Klinik Sehat Bersama
Cuci AC 4 unit x 75.000 = 300.000
Isi freon 1 unit = 250.000
Total: Rp 550.000
Jatuh tempo: 20 Maret 2026
Untuk pembayaran, silakan transfer ke Bank Mandiri a.n. Dingin Jaya.
Terima kasih.""", id="invoice with payment instructions"),

    pytest.param("Receipt", """MINIMARKET SEGAR
Jl. Anggrek 8, Depok
Struk No. 004512   Kasir: Wulan
Roti tawar     1   16.500
Susu UHT 1L    2   38.000
Telur 10 btr   1   27.500
TOTAL              82.000
TUNAI             100.000
KEMBALI            18.000""", id="struk of a minimarket"),

    pytest.param("Receipt", """THE COPPER KETTLE
Table 6   15/05/2026 12:41
2 x Flat white    $9.00
1 x Carrot cake   $5.50
Subtotal         $14.50
Tax 8%            $1.16
Total            $15.66
Thank you! Please keep this receipt.""", id="receipt of a cafe"),

    pytest.param("Receipt", """KUITANSI PEMBAYARAN
Telah terima dari: Orang tua Nabila Putri (kelas 5B)
Uang sejumlah: Tiga ratus lima puluh ribu rupiah
Untuk pembayaran: iuran sekolah bulan Agustus
Jumlah: Rp 350.000
Semarang, 3 Agustus 2026
Bendahara, Sri Lestari""", id="kuitansi for a school fee"),

    pytest.param("Receipt", """KWITANSI
No. 57/KS/2026
Sudah terima dari : Ibu Ratna Dewi
Banyaknya uang    : Satu juta dua ratus ribu rupiah
Guna membayar     : Uang muka kamar kos bulan Juni
Yogyakarta, 2 Juni 2026""", id="kwitansi, the other common spelling"),

    pytest.param("Contract", """RESIDENTIAL LEASE AGREEMENT
This agreement is made on 1 April 2026 by and between Martin Cole (the "Landlord") and
Priya Nair (the "Tenant"), hereinafter called the parties.
1. The Landlord lets the flat at 9 Elm Court for twelve months.
2. The rent of $950 is payable on the first day of each month.""", id="lease agreement"),

    pytest.param("Contract", """SURAT PERJANJIAN KERJA
1. Dewi Anggraini, pemilik Dapur Kenanga, selanjutnya disebut PIHAK PERTAMA.
2. Fajar Nugroho, selanjutnya disebut PIHAK KEDUA.
Pasal 1: Pihak Kedua bekerja sebagai juru masak selama satu tahun.
Pasal 2: Pihak Pertama membayar gaji Rp 3.500.000 setiap bulan.""", id="employment contract"),

    pytest.param("Contract", """PERJANJIAN JUAL BELI TANAH
Pihak Pertama menjual kepada Pihak Kedua sebidang tanah seluas 240 m2 di Karangsari.
Pihak Pertama telah terima dari Pihak Kedua uang sejumlah Rp 180.000.000.
Kudus, 9 April 2026""", id="sale contract with the wording of a kuitansi"),

    pytest.param("Resume", """Laura Bennett
laura.bennett@example.com, Leeds
Experience
2021-2026 Nurse, St Mary's Hospital
2018-2021 Care assistant, Oakfield Home
Education
BSc Nursing, University of Leeds, 2018
Skills: first aid, patient records, German""", id="resume of a nurse"),

    pytest.param("Resume", """DAFTAR RIWAYAT HIDUP
Nama: Rizky Pratama
Tempat, tanggal lahir: Malang, 8 Juli 1999
Pendidikan: S1 Teknik Sipil, 2017-2021
Pengalaman: pengawas lapangan, 2021-2026
Keahlian: AutoCAD, manajemen proyek""", id="riwayat hidup of an engineer"),

    pytest.param("Report", """Quarterly Safety Report
Executive summary
Two minor incidents were recorded between July and September.
Findings
Both happened in the loading bay during the evening shift.
Conclusion
Better lighting is needed before the end of the year.""", id="safety report"),

    pytest.param("Report", """LAPORAN PRAKTIKUM BIOLOGI
Pendahuluan
Percobaan ini mengamati kecambah di tempat gelap dan di tempat terang.
Hasil dan analisis
Kecambah di tempat gelap tumbuh lebih tinggi, tetapi daunnya pucat.
Kesimpulan
Cahaya memengaruhi warna daun.""", id="laporan of a school experiment"),

    pytest.param("Letter", """18 September 2026
Dear Mrs. Okafor,
Thank you for offering to host the reading club in your garden. We would be delighted to
come on Saturday, and we will bring our own chairs.
Kind regards,
Thomas Reed""", id="personal letter"),

    pytest.param("Letter", """MEMO
To: All staff
From: Facilities
The lower car park is closed on Friday for repainting. Please use the street entrance.
Regards,
Nina""", id="memo to the staff"),

    pytest.param("Letter", """Perihal: Iuran kebersihan
Kepada Yth. Bendahara RW 03
Dengan hormat,
Bersama surat ini kami kirimkan uang sejumlah Rp 750.000 untuk pembayaran iuran triwulan ini.
Atas perhatiannya kami ucapkan terima kasih.
Hormat kami,
Keluarga Wijaya""", id="letter that comes with money"),

    # One everyday keyword in ordinary prose
    pytest.param("Unknown", """The choir gave twelve concerts last season. A total of 3,400 people came, more than the
old hall could ever have seated, and the last evening was sold out weeks in advance.""", id="total in prose"),

    pytest.param("Unknown", """As regards the garden, the new owners have kept the pear trees and planted lavender along
the path. The pond is gone, because their youngest child cannot swim yet.""", id="regards in prose"),

    pytest.param("Unknown", """Setelah tiga bulan diperbaiki, jembatan di Desa Sukamaju kembali dibuka untuk umum. Warga
bisa menyeberang tanpa memutar lewat jalan raya, dan anak-anak berangkat lebih siang.""", id="kembali in prose"),

    # An everyday keyword that is not the label of an amount, next to a real keyword
    pytest.param("Unknown", """The landlord finally sent the invoice for the broken window. The total surprised us, because
the glazier had spoken of half that sum on the phone.""", id="invoice and total in prose"),

    pytest.param("Unknown", """Pak Karno menemukan dompet di halte dan mengantarnya ke kantor polisi. Sore itu juga dompet
kembali ke pemiliknya. "Terima kasih, isinya masih lengkap," kata sang pemilik.""", id="kembali and terima kasih in prose"),

    pytest.param("Unknown", """SAYUR ASEM
Bahan: 100 g kacang panjang, 1 buah jagung manis, 50 g melinjo
1. Rebus 1,5 liter air, lalu masukkan melinjo dan jagung.
2. Tambahkan bumbu halus dan asam jawa, masak sampai matang.""", id="recipe"),
])
def test_document_type(expected, text):
    assert local_ai.classify(text) == expected
