import csv
import io
import os
import re
import sqlite3
from urllib.parse import quote
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash, session, Response
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
from functools import wraps

app = Flask(__name__)
app.secret_key = 'niahouse_super_rahasia'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///kos.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join('static', 'bukti_bayar')

INFO_PEMBAYARAN = {
    'wa_owner': '6282183123273',
    'bank': 'BCA / BRI',
    'no_rek': '1234-5678-90',
    'atas_nama': 'Nia (Owner Nia House)',
    'ewallet': 'DANA / GoPay: 0821-8312-3273'
}

BULAN_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember"
]

db = SQLAlchemy(app)
migrate = Migrate(app, db)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    nama = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False)


class Kamar(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nomor_kamar = db.Column(db.String(20), unique=True, nullable=False)
    harga = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), default='Kosong')
    penghuni = db.relationship('Penghuni', backref='kamar', lazy=True, cascade="all, delete")


class Penghuni(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    no_hp = db.Column(db.String(20), nullable=False)
    tanggal_masuk = db.Column(db.String(20), nullable=False)
    durasi_bulan = db.Column(db.Integer, default=1, nullable=False)
    kamar_id = db.Column(db.Integer, db.ForeignKey('kamar.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    tagihan = db.relationship('Tagihan', backref='penghuni', lazy=True, cascade="all, delete")
    keluhan = db.relationship('Keluhan', backref='penghuni', lazy=True, cascade="all, delete")


class Tagihan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    penghuni_id = db.Column(db.Integer, db.ForeignKey('penghuni.id'), nullable=False)
    bulan = db.Column(db.String(50), nullable=False)
    nominal = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(30), default='Belum Bayar')
    bukti_bayar = db.Column(db.String(255), nullable=True)
    batas_waktu = db.Column(db.String(30), nullable=True)


class Keluhan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    penghuni_id = db.Column(db.Integer, db.ForeignKey('penghuni.id'), nullable=False)
    pesan = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default='Menunggu')


class InfoKos(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    judul = db.Column(db.String(150), nullable=False)
    konten = db.Column(db.Text, nullable=False)
    tanggal = db.Column(db.String(20), nullable=False)


class Notifikasi(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    judul = db.Column(db.String(150), nullable=False)
    pesan = db.Column(db.Text, nullable=False)
    dibaca = db.Column(db.Boolean, default=False, nullable=False)
    waktu = db.Column(db.String(30), nullable=False)


class Pengeluaran(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    judul = db.Column(db.String(150), nullable=False)
    kategori = db.Column(db.String(50), default='Kerusakan Kos', nullable=False)
    nominal = db.Column(db.Integer, nullable=False)
    tanggal = db.Column(db.String(20), nullable=False)
    keterangan = db.Column(db.Text, nullable=True)


def format_tanggal_id(tanggal_str):
    try:
        tgl = datetime.strptime(tanggal_str, '%Y-%m-%d')
        return f"{tgl.day:02d} {BULAN_ID[tgl.month]} {tgl.year}"
    except Exception:
        return tanggal_str or "-"


def hitung_sampai_bulan(tanggal_masuk_str, durasi_bulan=1):
    try:
        tgl_mulai = datetime.strptime(tanggal_masuk_str, '%Y-%m-%d')
    except Exception:
        return "-"
    durasi = max(1, int(durasi_bulan or 1))
    total_bulan = (tgl_mulai.year * 12 + (tgl_mulai.month - 1)) + (durasi - 1)
    tahun_akhir = total_bulan // 12
    bulan_akhir = (total_bulan % 12) + 1
    return f"{BULAN_ID[bulan_akhir]} {tahun_akhir}"


def buat_link_wa_admin(nama, no_hp, nomor_kamar, durasi_bulan, tgl_masuk_id, sampai_bln, total_nominal):
    pesan = (
        f"Halo Admin Nia House, saya ingin konfirmasi pengajuan sewa kamar:\n"
        f"- Nama: {nama}\n"
        f"- No. HP/WA: {no_hp}\n"
        f"- Kamar: {nomor_kamar}\n"
        f"- Durasi Sewa: {durasi_bulan} Bulan\n"
        f"- Registrasi Awal: {tgl_masuk_id}\n"
        f"- Sampai Bulan: {sampai_bln}\n"
        f"- Total Tagihan: Rp {total_nominal:,}".replace(",", ".")
    )
    return f"https://wa.me/{INFO_PEMBAYARAN['wa_owner']}?text={quote(pesan)}"


def kunci_urut_kamar(nomor_kamar):
    teks = (nomor_kamar or "").strip().lower()
    bagian = re.split(r'(\d+)', teks)
    hasil = []
    for b in bagian:
        if b.isdigit():
            hasil.append((0, int(b), ""))
        else:
            hasil.append((1, 0, b))
    return hasil


def buat_notifikasi(judul, pesan):
    db.session.add(Notifikasi(
        judul=judul,
        pesan=pesan,
        dibaca=False,
        waktu=datetime.now().strftime('%Y-%m-%d %H:%M')
    ))


with app.app_context():
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    db.create_all()

    db_path = os.path.join('instance', 'kos.db')
    if os.path.exists(db_path):
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cols_tagihan = [row[1] for row in cur.execute("PRAGMA table_info(tagihan)").fetchall()]
        if 'bukti_bayar' not in cols_tagihan:
            cur.execute("ALTER TABLE tagihan ADD COLUMN bukti_bayar VARCHAR(255)")
        if 'batas_waktu' not in cols_tagihan:
            cur.execute("ALTER TABLE tagihan ADD COLUMN batas_waktu VARCHAR(30)")

        cols_penghuni = [row[1] for row in cur.execute("PRAGMA table_info(penghuni)").fetchall()]
        if 'durasi_bulan' not in cols_penghuni:
            cur.execute("ALTER TABLE penghuni ADD COLUMN durasi_bulan INTEGER DEFAULT 1")
        conn.commit()
        conn.close()

    if not User.query.filter_by(username='owner').first():
        db.session.add(User(
            username='owner',
            password=generate_password_hash('owner123'),
            nama='Nia (Owner)',
            role='super_admin'
        ))
    if not User.query.filter_by(username='staf').first():
        db.session.add(User(
            username='staf',
            password=generate_password_hash('staf123'),
            nama='Staf Kos',
            role='staf'
        ))

    daftar_kamar_awal = [
        {'nomor_kamar': 'A03', 'harga': 150000},
        {'nomor_kamar': 'A04', 'harga': 150000},
        {'nomor_kamar': 'B01 (AC)', 'harga': 250000},
        {'nomor_kamar': 'B02 (AC)', 'harga': 250000},
        {'nomor_kamar': 'VIP-01', 'harga': 350000},
    ]
    for item in daftar_kamar_awal:
        if not Kamar.query.filter_by(nomor_kamar=item['nomor_kamar']).first():
            db.session.add(Kamar(nomor_kamar=item['nomor_kamar'], harga=item['harga'], status='Kosong'))
    db.session.commit()


def cek_kadaluarsa_booking():
    sekarang = datetime.now()
    tagihan_pending = Tagihan.query.filter_by(status='Belum Bayar').all()
    for t in tagihan_pending:
        if t.batas_waktu:
            try:
                deadline = datetime.strptime(t.batas_waktu, '%Y-%m-%d %H:%M:%S')
                if sekarang > deadline:
                    p = Penghuni.query.get(t.penghuni_id)
                    if p:
                        kamar = Kamar.query.get(p.kamar_id)
                        no_kmr = kamar.nomor_kamar if kamar else '-'
                        if kamar:
                            kamar.status = 'Kosong'
                        db.session.add(InfoKos(
                            judul=f"[Info Sistem] Auto-Batal Kamar {no_kmr}",
                            konten=f"Pesanan {p.nama} ({p.no_hp}) untuk kamar {no_kmr} otomatis dibatalkan sistem karena melewati batas waktu pembayaran 24 jam.",
                            tanggal=sekarang.strftime('%Y-%m-%d')
                        ))
                        uid = p.user_id
                        db.session.delete(p)
                        if uid:
                            u = User.query.get(uid)
                            if u:
                                db.session.delete(u)
                    db.session.commit()
            except Exception:
                db.session.rollback()


@app.before_request
def before_every_request():
    cek_kadaluarsa_booking()


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('katalog'))
        return f(*args, **kwargs)
    return decorated_function


def roles_required(*roles):
    def wrapper(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if session.get('role') not in roles:
                flash("Anda tidak berhak mengakses halaman ini!", "error")
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        return decorated_function
    return wrapper


@app.route('/katalog')
def katalog():
    kamar_kosong = sorted(
        Kamar.query.filter_by(status='Kosong').all(),
        key=lambda k: kunci_urut_kamar(k.nomor_kamar)
    )
    sudah_sewa = False
    if session.get('role') == 'mahasiswa':
        sudah_sewa = Penghuni.query.filter_by(user_id=session.get('user_id')).first() is not None
    return render_template('katalog.html', kamar_kosong=kamar_kosong, sudah_sewa=sudah_sewa)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('index'))
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form.get('username')).first()
        if user and check_password_hash(user.password, request.form.get('password')):
            session['user_id'] = user.id
            session['username'] = user.username
            session['nama'] = user.nama
            session['role'] = user.role
            flash(f"Selamat datang, {user.nama}!", "success")
            return redirect(url_for('index'))
        flash("Username atau Password salah!", "error")
    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        nama = request.form.get('nama', '').strip()
        password = request.form.get('password')

        if not username or not nama or not password:
            flash("Nama, nomor HP/WA, dan password wajib diisi!", "error")
            return redirect(url_for('register'))

        if User.query.filter_by(username=username).first():
            flash("Nomor HP sudah terdaftar! Silakan login.", "error")
            return redirect(url_for('login'))

        try:
            user_baru = User(
                username=username,
                nama=nama,
                password=generate_password_hash(password),
                role='mahasiswa'
            )
            db.session.add(user_baru)
            db.session.commit()

            flash("Akun berhasil dibuat! Silakan login untuk memilih dan menyewa kamar.", "success")
            return redirect(url_for('login'))
        except Exception as e:
            db.session.rollback()
            flash(f"Terjadi kesalahan: {str(e)}", "error")
            return redirect(url_for('register'))

    return render_template('register.html')


@app.route('/sewa/<int:kamar_id>', methods=['GET', 'POST'])
@login_required
@roles_required('mahasiswa')
def sewa_kamar(kamar_id):
    user_id = session.get('user_id')

    penghuni_lama = Penghuni.query.filter_by(user_id=user_id).first()
    if penghuni_lama:
        flash("Akun Anda sudah terdaftar sebagai penghuni kamar aktif.", "error")
        return redirect(url_for('index'))

    kamar = Kamar.query.get_or_404(kamar_id)
    if kamar.status != 'Kosong':
        flash("Maaf, kamar tersebut sudah terisi oleh orang lain!", "error")
        return redirect(url_for('katalog'))

    if request.method == 'POST':
        durasi_bulan = request.form.get('durasi_bulan', default=1, type=int)
        durasi_bulan = max(1, durasi_bulan)

        try:
            tgl_masuk = datetime.today().strftime('%Y-%m-%d')
            tgl_masuk_id = format_tanggal_id(tgl_masuk)
            sampai_bln = hitung_sampai_bulan(tgl_masuk, durasi_bulan)
            total_nominal = kamar.harga * durasi_bulan

            kamar.status = 'Terisi'
            penghuni_baru = Penghuni(
                nama=session.get('nama'),
                no_hp=session.get('username'),
                tanggal_masuk=tgl_masuk,
                durasi_bulan=durasi_bulan,
                kamar_id=kamar.id,
                user_id=user_id
            )
            db.session.add(penghuni_baru)
            db.session.flush()

            label_bulan = f"Sewa {durasi_bulan} Bulan (s/d {sampai_bln})"
            batas_24_jam = (datetime.now() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
            db.session.add(Tagihan(
                penghuni_id=penghuni_baru.id,
                bulan=label_bulan,
                nominal=total_nominal,
                status='Belum Bayar',
                batas_waktu=batas_24_jam
            ))

            buat_notifikasi(
                judul=f"Penghuni Baru: {session.get('nama')} (Kamar {kamar.nomor_kamar})",
                pesan=f"No. WA {session.get('username')} mengajukan sewa {durasi_bulan} bulan (mulai {tgl_masuk_id} s/d {sampai_bln})."
            )

            db.session.commit()
            session['wa_konfirmasi_terakhir'] = buat_link_wa_admin(
                nama=session.get('nama'),
                no_hp=session.get('username'),
                nomor_kamar=kamar.nomor_kamar,
                durasi_bulan=durasi_bulan,
                tgl_masuk_id=tgl_masuk_id,
                sampai_bln=sampai_bln,
                total_nominal=total_nominal
            )
            flash(f"Pengajuan sewa Kamar {kamar.nomor_kamar} ({durasi_bulan} bulan) berhasil! Selesaikan pembayaran dalam 24 jam.", "success")
            return redirect(url_for('index'))
        except Exception as e:
            db.session.rollback()
            flash(f"Terjadi kesalahan saat memproses sewa: {str(e)}", "error")
            return redirect(url_for('katalog'))

    return render_template('sewa_kamar.html', kamar=kamar, info_bayar=INFO_PEMBAYARAN)


@app.route('/batal-sewa', methods=['POST'])
@login_required
@roles_required('mahasiswa')
def batal_sewa():
    user_id = session.get('user_id')
    penghuni = Penghuni.query.filter_by(user_id=user_id).first()
    alasan = request.form.get('alasan', 'Tidak disebutkan').strip()

    if not penghuni:
        flash("Data penyewaan tidak ditemukan.", "error")
        return redirect(url_for('index'))

    sudah_lunas = Tagihan.query.filter_by(penghuni_id=penghuni.id, status='Lunas').first()
    if sudah_lunas:
        flash("Pesanan tidak dapat dibatalkan karena pembayaran sudah lunas. Silakan hubungi Owner.", "error")
        return redirect(url_for('index'))

    try:
        kamar = Kamar.query.get(penghuni.kamar_id)
        nomor_kamar = kamar.nomor_kamar if kamar else '-'
        nama_klien = penghuni.nama
        no_hp_klien = penghuni.no_hp

        if kamar:
            kamar.status = 'Kosong'

        db.session.add(InfoKos(
            judul=f"[Info Sistem] Pembatalan Sewa Kamar {nomor_kamar}",
            konten=f"Calon penghuni {nama_klien} ({no_hp_klien}) membatalkan pesanan kamar {nomor_kamar}. Alasan: {alasan}. Unit kamar otomatis kembali Kosong.",
            tanggal=datetime.today().strftime('%Y-%m-%d')
        ))

        db.session.delete(penghuni)

        user = User.query.get(user_id)
        if user:
            db.session.delete(user)

        db.session.commit()
        session.clear()
        flash(f"Pesanan Kamar {nomor_kamar} berhasil dibatalkan.", "success")
        return redirect(url_for('katalog'))
    except Exception as e:
        db.session.rollback()
        flash(f"Gagal membatalkan pesanan: {str(e)}", "error")
        return redirect(url_for('index'))


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if 'user_id' in session:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        nama = request.form.get('nama', '').strip()
        password_baru = request.form.get('password_baru')

        user = User.query.filter_by(username=username, role='mahasiswa').first()
        if not user:
            flash("Nomor HP tidak ditemukan!", "error")
            return redirect(url_for('forgot_password'))

        if user.nama.lower() != nama.lower():
            flash("Nama lengkap tidak sesuai dengan data akun!", "error")
            return redirect(url_for('forgot_password'))

        user.password = generate_password_hash(password_baru)
        db.session.commit()
        flash("Password berhasil diubah! Silakan login dengan password baru.", "success")
        return redirect(url_for('login'))

    return render_template('forgot_password.html')


@app.route('/logout')
def logout():
    session.clear()
    flash("Berhasil logout.", "success")
    return redirect(url_for('katalog'))


@app.route('/')
@login_required
def index():
    if session.get('role') == 'mahasiswa':
        penghuni = Penghuni.query.filter_by(user_id=session['user_id']).first()
        tagihan = Tagihan.query.filter_by(penghuni_id=penghuni.id).order_by(Tagihan.id.desc()).all() if penghuni else []
        raw_infos = InfoKos.query.order_by(InfoKos.id.desc()).all()
        infos = [
            {
                'judul': inf.judul,
                'konten': inf.konten,
                'tanggal_id': format_tanggal_id(inf.tanggal)
            }
            for inf in raw_infos
        ]
        bisa_batal = False
        wa_link = session.get('wa_konfirmasi_terakhir')
        if penghuni:
            sudah_lunas = Tagihan.query.filter_by(penghuni_id=penghuni.id, status='Lunas').first()
            bisa_batal = (sudah_lunas is None)
            if not wa_link:
                durasi = penghuni.durasi_bulan or 1
                tgl_id = format_tanggal_id(penghuni.tanggal_masuk)
                sampai_bln = hitung_sampai_bulan(penghuni.tanggal_masuk, durasi)
                total_nom = (penghuni.kamar.harga if penghuni.kamar else 0) * durasi
                wa_link = buat_link_wa_admin(
                    nama=penghuni.nama,
                    no_hp=penghuni.no_hp,
                    nomor_kamar=penghuni.kamar.nomor_kamar if penghuni.kamar else '-',
                    durasi_bulan=durasi,
                    tgl_masuk_id=tgl_id,
                    sampai_bln=sampai_bln,
                    total_nominal=total_nom
                )
        return render_template(
            'index.html',
            p=penghuni,
            tagihan=tagihan,
            infos=infos,
            bisa_batal=bisa_batal,
            info_bayar=INFO_PEMBAYARAN,
            wa_link=wa_link
        )
    else:
        kamar_aktif = Kamar.query.filter_by(status='Terisi').all()
        log_batal = InfoKos.query.filter(InfoKos.judul.like('%[Info Sistem]%')).order_by(InfoKos.id.desc()).limit(5).all()
        notifikasi_baru = Notifikasi.query.filter_by(dibaca=False).order_by(Notifikasi.id.desc()).all()

        uang_masuk = sum(t.nominal for t in Tagihan.query.filter_by(status='Lunas').all())
        pengeluaran_kerusakan = sum(x.nominal for x in Pengeluaran.query.all())
        saldo_bersih = uang_masuk - pengeluaran_kerusakan
        estimasi_pendapatan = sum(k.harga for k in kamar_aktif)

        return render_template(
            'index.html',
            p=None,
            total_kamar=Kamar.query.count(),
            kamar_kosong=Kamar.query.filter_by(status='Kosong').count(),
            kamar_terisi=len(kamar_aktif),
            total_penghuni=Penghuni.query.count(),
            estimasi_pendapatan=estimasi_pendapatan,
            uang_masuk=uang_masuk,
            pengeluaran_kerusakan=pengeluaran_kerusakan,
            saldo_bersih=saldo_bersih,
            log_batal=log_batal,
            notifikasi_baru=notifikasi_baru
        )


@app.route('/keuangan', methods=['GET', 'POST'])
@login_required
@roles_required('super_admin', 'staf')
def kelola_keuangan():
    if request.method == 'POST':
        judul = request.form.get('judul', '').strip()
        kategori = request.form.get('kategori', 'Kerusakan Kos').strip()
        nominal = request.form.get('nominal', type=int)
        keterangan = request.form.get('keterangan', '').strip()
        tanggal_input = request.form.get('tanggal') or datetime.today().strftime('%Y-%m-%d')

        if not judul or not nominal or nominal <= 0:
            flash("Judul dan nominal pengeluaran wajib diisi dengan benar!", "error")
            return redirect(url_for('kelola_keuangan'))

        db.session.add(Pengeluaran(
            judul=judul,
            kategori=kategori,
            nominal=nominal,
            tanggal=tanggal_input,
            keterangan=keterangan
        ))
        db.session.commit()
        flash("Catatan pengeluaran kerusakan kos berhasil disimpan!", "success")
        return redirect(url_for('kelola_keuangan'))

    kamar_aktif = Kamar.query.filter_by(status='Terisi').all()
    estimasi_pendapatan = sum(k.harga for k in kamar_aktif)
    uang_masuk = sum(t.nominal for t in Tagihan.query.filter_by(status='Lunas').all())

    daftar_pengeluaran_raw = Pengeluaran.query.order_by(Pengeluaran.id.desc()).all()
    pengeluaran_kerusakan = sum(x.nominal for x in daftar_pengeluaran_raw)
    saldo_bersih = uang_masuk - pengeluaran_kerusakan

    daftar_pengeluaran = [
        {
            'judul': x.judul,
            'kategori': x.kategori,
            'nominal': x.nominal,
            'tanggal_id': format_tanggal_id(x.tanggal),
            'keterangan': x.keterangan or '-'
        }
        for x in daftar_pengeluaran_raw
    ]

    return render_template(
        'keuangan.html',
        estimasi_pendapatan=estimasi_pendapatan,
        uang_masuk=uang_masuk,
        pengeluaran_kerusakan=pengeluaran_kerusakan,
        saldo_bersih=saldo_bersih,
        daftar_pengeluaran=daftar_pengeluaran,
        tanggal_hari_ini=datetime.today().strftime('%Y-%m-%d')
    )


@app.route('/laporan')
@login_required
@roles_required('super_admin', 'staf')
def laporan_lengkap():
    data_penghuni = sorted(
        Penghuni.query.all(),
        key=lambda p: kunci_urut_kamar(p.kamar.nomor_kamar if p.kamar else "")
    )
    rekap_penghuni = []
    for p in data_penghuni:
        rekap_penghuni.append({
            'nama': p.nama,
            'no_hp': p.no_hp,
            'nomor_kamar': p.kamar.nomor_kamar if p.kamar else '-',
            'harga_kamar': p.kamar.harga if p.kamar else 0,
            'mulai_tanggal': format_tanggal_id(p.tanggal_masuk),
            'durasi_bulan': p.durasi_bulan or 1,
            'sampai_bulan': hitung_sampai_bulan(p.tanggal_masuk, p.durasi_bulan or 1)
        })

    daftar_tagihan = Tagihan.query.order_by(Tagihan.id.desc()).all()
    daftar_pengeluaran_raw = Pengeluaran.query.order_by(Pengeluaran.id.desc()).all()
    daftar_pengeluaran = [
        {
            'judul': x.judul,
            'kategori': x.kategori,
            'nominal': x.nominal,
            'tanggal_id': format_tanggal_id(x.tanggal),
            'keterangan': x.keterangan or '-'
        }
        for x in daftar_pengeluaran_raw
    ]

    kamar_aktif = Kamar.query.filter_by(status='Terisi').all()
    estimasi_pendapatan = sum(k.harga for k in kamar_aktif)
    uang_masuk = sum(t.nominal for t in Tagihan.query.filter_by(status='Lunas').all())
    tagihan_pending = sum(t.nominal for t in Tagihan.query.filter(Tagihan.status != 'Lunas').all())
    pengeluaran_kerusakan = sum(x.nominal for x in daftar_pengeluaran_raw)
    saldo_bersih = uang_masuk - pengeluaran_kerusakan

    return render_template(
        'laporan.html',
        tanggal_cetak=format_tanggal_id(datetime.today().strftime('%Y-%m-%d')),
        total_kamar=Kamar.query.count(),
        kamar_terisi=len(kamar_aktif),
        kamar_kosong=Kamar.query.filter_by(status='Kosong').count(),
        estimasi_pendapatan=estimasi_pendapatan,
        uang_masuk=uang_masuk,
        tagihan_pending=tagihan_pending,
        pengeluaran_kerusakan=pengeluaran_kerusakan,
        saldo_bersih=saldo_bersih,
        rekap_penghuni=rekap_penghuni,
        daftar_tagihan=daftar_tagihan,
        daftar_pengeluaran=daftar_pengeluaran
    )


@app.route('/laporan/export-csv')
@login_required
@roles_required('super_admin', 'staf')
def export_laporan_csv():
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(['LAPORAN PENYEWAAN & TRANSAKSI NIA HOUSE'])
    writer.writerow(['Tanggal Cetak', format_tanggal_id(datetime.today().strftime('%Y-%m-%d'))])
    writer.writerow([])

    writer.writerow(['NO', 'NAMA PENGHUNI', 'NO HP / WA', 'KAMAR', 'REGISTRASI AWAL', 'DURASI (BULAN)', 'SAMPAI BULAN', 'TARIF / BULAN'])
    data_penghuni = sorted(
        Penghuni.query.all(),
        key=lambda p: kunci_urut_kamar(p.kamar.nomor_kamar if p.kamar else "")
    )
    for idx, p in enumerate(data_penghuni, start=1):
        writer.writerow([
            idx,
            p.nama,
            p.no_hp,
            p.kamar.nomor_kamar if p.kamar else '-',
            format_tanggal_id(p.tanggal_masuk),
            p.durasi_bulan or 1,
            hitung_sampai_bulan(p.tanggal_masuk, p.durasi_bulan or 1),
            p.kamar.harga if p.kamar else 0
        ])

    writer.writerow([])
    writer.writerow(['RIWAYAT TRANSAKSI TAGIHAN'])
    writer.writerow(['NO', 'NAMA PENGHUNI', 'KAMAR', 'PERIODE / KETERANGAN', 'NOMINAL', 'STATUS'])
    for idx, t in enumerate(Tagihan.query.order_by(Tagihan.id.desc()).all(), start=1):
        writer.writerow([
            idx,
            t.penghuni.nama if t.penghuni else '-',
            t.penghuni.kamar.nomor_kamar if (t.penghuni and t.penghuni.kamar) else '-',
            t.bulan,
            t.nominal,
            t.status
        ])

    writer.writerow([])
    writer.writerow(['RIWAYAT PENGELUARAN KERUSAKAN & PEMELIHARAAN'])
    writer.writerow(['NO', 'TANGGAL', 'KEPERLUAN', 'KATEGORI', 'NOMINAL', 'CATATAN'])
    for idx, x in enumerate(Pengeluaran.query.order_by(Pengeluaran.id.desc()).all(), start=1):
        writer.writerow([
            idx,
            format_tanggal_id(x.tanggal),
            x.judul,
            x.kategori,
            x.nominal,
            x.keterangan or '-'
        ])

    csv_data = output.getvalue()
    output.close()

    return Response(
        '\ufeff' + csv_data,
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename=Laporan_Nia_House.csv'}
    )


@app.route('/notifikasi/baca-semua', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def baca_semua_notifikasi():
    Notifikasi.query.filter_by(dibaca=False).update({'dibaca': True})
    db.session.commit()
    flash("Semua notifikasi telah ditandai sudah dibaca.", "success")
    return redirect(request.referrer or url_for('kelola_penghuni'))


@app.route('/api/kamar', methods=['GET'])
@login_required
def get_kamar():
    semua_kamar = sorted(Kamar.query.all(), key=lambda k: kunci_urut_kamar(k.nomor_kamar))
    return jsonify([{'id': k.id, 'nomor_kamar': k.nomor_kamar, 'harga': k.harga, 'status': k.status} for k in semua_kamar])


@app.route('/kamar')
@login_required
@roles_required('super_admin', 'staf')
def kelola_kamar():
    daftar_kamar = sorted(Kamar.query.all(), key=lambda k: kunci_urut_kamar(k.nomor_kamar))
    return render_template('kamar.html', kamar=daftar_kamar)


@app.route('/kamar/tambah', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def tambah_kamar():
    if Kamar.query.filter_by(nomor_kamar=request.form.get('nomor_kamar')).first():
        flash("Nomor kamar sudah ada!", "error")
    else:
        db.session.add(Kamar(nomor_kamar=request.form.get('nomor_kamar'), harga=request.form.get('harga'), status='Kosong'))
        db.session.commit()
        flash("Kamar berhasil ditambahkan!", "success")
    return redirect(url_for('kelola_kamar'))


@app.route('/penghuni')
@login_required
@roles_required('super_admin', 'staf')
def kelola_penghuni():
    search_query = request.args.get('search', '').strip()
    if search_query:
        data_penghuni = Penghuni.query.filter(Penghuni.nama.ilike(f'%{search_query}%')).all()
    else:
        data_penghuni = Penghuni.query.all()

    data_penghuni = sorted(
        data_penghuni,
        key=lambda p: kunci_urut_kamar(p.kamar.nomor_kamar if p.kamar else "")
    )

    rekap_penghuni = []
    for p in data_penghuni:
        rekap_penghuni.append({
            'p': p,
            'mulai_tanggal': format_tanggal_id(p.tanggal_masuk),
            'durasi_bulan': p.durasi_bulan or 1,
            'sampai_bulan': hitung_sampai_bulan(p.tanggal_masuk, p.durasi_bulan or 1)
        })

    kamar_kosong = sorted(
        Kamar.query.filter_by(status='Kosong').all(),
        key=lambda k: kunci_urut_kamar(k.nomor_kamar)
    )

    notifikasi_baru = Notifikasi.query.filter_by(dibaca=False).order_by(Notifikasi.id.desc()).all()

    return render_template(
        'penghuni.html',
        penghuni=data_penghuni,
        rekap_penghuni=rekap_penghuni,
        kamar_kosong=kamar_kosong,
        search_query=search_query,
        notifikasi_baru=notifikasi_baru
    )


@app.route('/penghuni/tambah', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def tambah_penghuni():
    kamar_id = request.form.get('kamar_id')
    no_hp = request.form.get('no_hp')
    nama = request.form.get('nama')
    durasi_bulan = request.form.get('durasi_bulan', default=1, type=int)
    durasi_bulan = max(1, durasi_bulan)

    if not kamar_id or not no_hp or not nama:
        flash("Gagal! Pastikan semua form diisi.", "error")
        return redirect(url_for('kelola_penghuni'))

    kamar = Kamar.query.get(kamar_id)
    if Penghuni.query.filter_by(no_hp=no_hp).first():
        flash("Gagal! Nomor HP ini sudah terdaftar sebagai penghuni di kamar lain.", "error")
        return redirect(url_for('kelola_penghuni'))

    try:
        kamar.status = 'Terisi'
        user = User.query.filter_by(username=no_hp).first()
        if not user:
            user = User(username=no_hp, password=generate_password_hash('kos123'), nama=nama, role='mahasiswa')
            db.session.add(user)
            db.session.flush()

        tgl_masuk = datetime.today().strftime('%Y-%m-%d')
        tgl_masuk_id = format_tanggal_id(tgl_masuk)
        sampai_bln = hitung_sampai_bulan(tgl_masuk, durasi_bulan)

        penghuni_baru = Penghuni(
            nama=nama,
            no_hp=no_hp,
            tanggal_masuk=tgl_masuk,
            durasi_bulan=durasi_bulan,
            kamar_id=kamar.id,
            user_id=user.id
        )
        db.session.add(penghuni_baru)
        db.session.flush()

        db.session.add(Tagihan(
            penghuni_id=penghuni_baru.id,
            bulan=f"Sewa {durasi_bulan} Bulan (s/d {sampai_bln})",
            nominal=kamar.harga * durasi_bulan,
            status='Belum Bayar'
        ))

        buat_notifikasi(
            judul=f"Check-in Baru: {nama} (Kamar {kamar.nomor_kamar})",
            pesan=f"No. WA {no_hp} terdaftar selama {durasi_bulan} bulan (mulai {tgl_masuk_id} s/d {sampai_bln})."
        )

        db.session.commit()
        flash(f"{nama} berhasil check-in untuk {durasi_bulan} bulan (s/d {sampai_bln})!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Terjadi kesalahan sistem: {str(e)}", "error")

    return redirect(url_for('kelola_penghuni'))


@app.route('/penghuni/reset-password/<int:user_id>', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def reset_password_penghuni(user_id):
    user = User.query.get_or_404(user_id)
    user.password = generate_password_hash('kos123')
    db.session.commit()
    flash(f"Password untuk {user.nama} ({user.username}) berhasil direset menjadi 'kos123'!", "success")
    return redirect(url_for('kelola_penghuni'))


@app.route('/penghuni/detail/<int:id>')
@login_required
@roles_required('super_admin', 'staf')
def detail_penghuni(id):
    p = Penghuni.query.get_or_404(id)
    tanggal_masuk_id = format_tanggal_id(p.tanggal_masuk)
    sampai_bulan = hitung_sampai_bulan(p.tanggal_masuk, p.durasi_bulan or 1)
    return render_template(
        'detail_penghuni.html',
        p=p,
        tanggal_masuk_id=tanggal_masuk_id,
        sampai_bulan=sampai_bulan
    )


@app.route('/tagihan')
@login_required
@roles_required('super_admin', 'staf')
def kelola_tagihan():
    return render_template('tagihan.html', tagihan=Tagihan.query.order_by(Tagihan.id.desc()).all(), penghuni=Penghuni.query.all())


@app.route('/tagihan/buat', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def buat_tagihan():
    penghuni_id = request.form.get('penghuni_id')
    if not penghuni_id:
        flash("Gagal: Anda belum memilih penghuni!", "error")
        return redirect(url_for('kelola_tagihan'))

    p = Penghuni.query.get(penghuni_id)
    if p:
        db.session.add(Tagihan(penghuni_id=p.id, bulan=request.form.get('bulan'), nominal=p.kamar.harga))
        db.session.commit()
        flash("Tagihan sukses dibuat!", "success")
    return redirect(url_for('kelola_tagihan'))


@app.route('/tagihan/konfirmasi/<int:id>', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def konfirmasi_tagihan(id):
    t = Tagihan.query.get_or_404(id)
    t.status = 'Lunas'
    db.session.commit()
    flash("Pembayaran lunas dikonfirmasi!", "success")
    return redirect(url_for('kelola_tagihan'))


@app.route('/tagihan/bayar/<int:id>', methods=['POST'])
@login_required
def bayar_tagihan(id):
    t = Tagihan.query.get_or_404(id)
    file_bukti = request.files.get('bukti')
    if file_bukti and file_bukti.filename != '':
        ext = os.path.splitext(secure_filename(file_bukti.filename))[1].lower()
        if ext in ['.jpg', '.jpeg', '.png', '.webp']:
            nama_file = f"bukti_{t.id}_{int(datetime.now().timestamp())}{ext}"
            file_bukti.save(os.path.join(app.config['UPLOAD_FOLDER'], nama_file))
            t.bukti_bayar = nama_file
        else:
            flash("Format bukti transfer harus berupa gambar (JPG/PNG)!", "error")
            return redirect(url_for('index'))
    else:
        flash("Silakan pilih foto/screenshot bukti transfer terlebih dahulu!", "error")
        return redirect(url_for('index'))

    t.status = 'Menunggu Konfirmasi'
    db.session.commit()
    flash("Bukti transfer berhasil diunggah! Menunggu konfirmasi admin.", "success")
    return redirect(url_for('index'))


@app.route('/tagihan/kuitansi/<int:id>')
@login_required
def kuitansi_tagihan(id):
    t = Tagihan.query.get_or_404(id)
    if session.get('role') == 'mahasiswa':
        p = Penghuni.query.filter_by(user_id=session.get('user_id')).first()
        if not p or t.penghuni_id != p.id:
            flash("Anda tidak berhak melihat kuitansi ini!", "error")
            return redirect(url_for('index'))
    if t.status != 'Lunas':
        flash("Kuitansi hanya tersedia untuk tagihan yang sudah Lunas.", "error")
        return redirect(url_for('index'))
    return render_template('kuitansi.html', t=t, tanggal_cetak=format_tanggal_id(datetime.today().strftime('%Y-%m-%d')))


@app.route('/keluhan', methods=['GET', 'POST'])
@login_required
def keluhan():
    p = None
    if session.get('role') == 'mahasiswa':
        p = Penghuni.query.filter_by(user_id=session.get('user_id')).first()

    if request.method == 'POST' and session.get('role') == 'mahasiswa':
        if not p:
            flash("Anda belum punya kamar, tidak bisa mengirim keluhan.", "error")
            return redirect(url_for('keluhan'))
        db.session.add(Keluhan(penghuni_id=p.id, pesan=request.form.get('pesan')))
        db.session.commit()
        flash("Keluhan terkirim!", "success")
        return redirect(url_for('keluhan'))

    if session.get('role') == 'mahasiswa':
        data_keluhan = Keluhan.query.filter_by(penghuni_id=p.id).all() if p else []
    else:
        data_keluhan = Keluhan.query.all()
    return render_template('keluhan.html', keluhan=data_keluhan, p=p)


@app.route('/keluhan/update/<int:id>', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def update_keluhan(id):
    k = Keluhan.query.get_or_404(id)
    k.status = request.form.get('status')
    db.session.commit()
    flash("Status keluhan diupdate!", "success")
    return redirect(url_for('keluhan'))


@app.route('/info', methods=['POST'])
@login_required
@roles_required('super_admin', 'staf')
def tambah_info():
    db.session.add(InfoKos(
        judul=request.form.get('judul'),
        konten=request.form.get('konten'),
        tanggal=datetime.today().strftime('%Y-%m-%d')
    ))
    db.session.commit()
    flash("Pengumuman dipublikasi!", "success")
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(debug=True)