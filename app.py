import base64
import os
from functools import wraps
from dotenv import load_dotenv
from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
import requests
from werkzeug.utils import secure_filename

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "kunci_rahasia_kos_yevia_2026")

# Konfigurasi Database PostgreSQL (Neon) dari Environment Variable Vercel
# Menggunakan fallback ke SQLite lokal jika dijalankan offline di komputer
db_url = (os.environ.get("DATABASE_URL") or "").strip()
if db_url:
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif db_url.startswith("postgresql://") and "+psycopg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = db_url or "sqlite:///kos.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
}

db = SQLAlchemy(app)

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "123")

# --- KONFIGURASI GITHUB API ---
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
REPO_OWNER = "oktaviandwipramudya504-sys"
REPO_NAME = "kos-yevia-baru"
BRANCH = "main"


# --- MODEL DATABASE ---
class Kamar(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nomor = db.Column(db.String(50), nullable=False)
    status = db.Column(db.String(20), default="Kosong")
    penghuni = db.Column(db.String(100), default="-")
    harga = db.Column(db.String(50), nullable=False)
    fasilitas = db.Column(db.Text, nullable=True)


class Penghuni(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    kamar = db.Column(db.String(50), nullable=False)
    telepon = db.Column(db.String(20), nullable=False)
    masuk = db.Column(db.String(50), nullable=False)


class Keuangan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tanggal = db.Column(db.String(50), nullable=False)
    keterangan = db.Column(db.String(200), nullable=False)
    tipe = db.Column(db.String(20), nullable=False)  # Masuk / Keluar
    jumlah = db.Column(db.Integer, nullable=False)
    bukti = db.Column(db.String(300), nullable=True)  # Menyimpan URL publik GitHub


# Buat tabel otomatis dalam application context (aman jika DB sedang cold-start)
with app.app_context():
    try:
        db.create_all()
    except Exception as exc:
        print(f"PERINGATAN db.create_all(): {exc!r}")


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "logged_in" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated_function


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if (
            request.form.get("username") == ADMIN_USERNAME
            and request.form.get("password") == ADMIN_PASSWORD
        ):
            session["logged_in"] = True
            return redirect(url_for("index"))
        error = "Username atau Password salah!"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.pop("logged_in", None)
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    daftar_kamar = Kamar.query.all()
    daftar_keuangan = Keuangan.query.all()

    total_kamar = len(daftar_kamar)
    terisi = sum(1 for k in daftar_kamar if k.status == "Terisi")
    kosong = total_kamar - terisi

    total_masuk = sum(x.jumlah for x in daftar_keuangan if x.tipe == "Masuk")
    total_keluar = sum(x.jumlah for x in daftar_keuangan if x.tipe == "Keluar")
    saldo_akhir = total_masuk - total_keluar

    return render_template(
        "index.html",
        total=total_kamar,
        terisi=terisi,
        kosong=kosong,
        saldo=saldo_akhir,
    )


@app.route("/kamar", methods=["GET", "POST"])
@login_required
def kamar():
    if request.method == "POST":
        nomor = (request.form.get("nomor") or "").strip()
        harga = (request.form.get("harga") or "").strip()
        fasilitas = (request.form.get("fasilitas") or "").strip()

        if not nomor or not harga:
            flash("Nomor kamar dan harga wajib diisi.", "error")
            return redirect(url_for("kamar"))

        try:
            new_kamar = Kamar(
                nomor=nomor,
                status="Kosong",
                penghuni="-",
                harga=harga,
                fasilitas=fasilitas,
            )
            db.session.add(new_kamar)
            db.session.commit()
            flash("Kamar berhasil ditambahkan.", "success")
        except Exception as exc:
            db.session.rollback()
            print(f"ERROR TAMBAH KAMAR: {exc!r}")
            flash("Gagal menyimpan kamar ke database.", "error")
        return redirect(url_for("kamar"))

    daftar_kamar = Kamar.query.all()
    return render_template("kamar.html", daftar=daftar_kamar)


@app.route("/kamar/hapus/<int:kamar_id>")
@login_required
def hapus_kamar(kamar_id):
    target = Kamar.query.get_or_404(kamar_id)
    try:
        db.session.delete(target)
        db.session.commit()
        flash("Kamar berhasil dihapus.", "success")
    except Exception as exc:
        db.session.rollback()
        print(f"ERROR HAPUS KAMAR: {exc!r}")
        flash("Gagal menghapus kamar.", "error")
    return redirect(url_for("kamar"))


@app.route("/penghuni", methods=["GET", "POST"])
@login_required
def penghuni():
    if request.method == "POST":
        nama = (request.form.get("nama") or "").strip()
        kamar_pilih = (request.form.get("kamar") or "-").strip() or "-"
        telepon = (request.form.get("telepon") or "").strip()
        masuk = (request.form.get("masuk") or "").strip()

        if not nama:
            flash("Nama penghuni wajib diisi.", "error")
            return redirect(url_for("penghuni"))

        try:
            new_penghuni = Penghuni(
                nama=nama,
                kamar=kamar_pilih,
                telepon=telepon or "-",
                masuk=masuk or "-",
            )
            db.session.add(new_penghuni)

            if kamar_pilih != "-":
                target_kamar = Kamar.query.filter_by(nomor=kamar_pilih).first()
                if target_kamar:
                    target_kamar.status = "Terisi"
                    target_kamar.penghuni = nama

            db.session.commit()
            flash("Penghuni berhasil ditambahkan.", "success")
        except Exception as exc:
            db.session.rollback()
            print(f"ERROR TAMBAH PENGHUNI: {exc!r}")
            flash("Gagal menyimpan penghuni ke database.", "error")
        return redirect(url_for("penghuni"))

    daftar_penghuni = Penghuni.query.all()
    print("Daftar penghuni dari DB:", len(daftar_penghuni))
    kamar_list = Kamar.query.all()
    return render_template(
        "penghuni.html", daftar=daftar_penghuni, kamar_list=kamar_list
    )


@app.route("/penghuni/hapus/<int:penghuni_id>")
@login_required
def hapus_penghuni(penghuni_id):
    target_penghuni = Penghuni.query.get_or_404(penghuni_id)
    try:
        if target_penghuni.kamar and target_penghuni.kamar != "-":
            target_kamar = Kamar.query.filter_by(nomor=target_penghuni.kamar).first()
            if target_kamar:
                target_kamar.status = "Kosong"
                target_kamar.penghuni = "-"

        db.session.delete(target_penghuni)
        db.session.commit()
        flash("Penghuni berhasil dihapus.", "success")
    except Exception as exc:
        db.session.rollback()
        print(f"ERROR HAPUS PENGHUNI: {exc!r}")
        flash("Gagal menghapus penghuni.", "error")
    return redirect(url_for("penghuni"))


def _upload_bukti_ke_github(file_storage):
    if not GITHUB_TOKEN:
        print("GAGAL UPLOAD GITHUB: GITHUB_TOKEN belum diatur.")
        return None

    raw_name = secure_filename(file_storage.filename or "")
    filename = (raw_name or file_storage.filename).replace(" ", "_")
    file_content = file_storage.read()
    if not file_content:
        return None

    encoded_content = base64.b64encode(file_content).decode("utf-8")
    path_in_repo = f"static/uploads/{filename}"
    url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/contents/{path_in_repo}"

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json",
    }

    try:
        check_response = requests.get(url, headers=headers, timeout=15)
        sha = (
            check_response.json().get("sha")
            if check_response.status_code == 200
            else None
        )

        payload = {
            "message": f"Upload otomatis bukti pembayaran {filename}",
            "content": encoded_content,
            "branch": BRANCH,
        }
        if sha:
            payload["sha"] = sha

        response = requests.put(url, json=payload, headers=headers, timeout=20)
        if response.status_code in (200, 201):
            return f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/{path_in_repo}"

        print(f"GAGAL UPLOAD GITHUB: {response.status_code} - {response.text}")
    except Exception as exc:
        print(f"ERROR REQUEST GITHUB: {exc!r}")

    return None


@app.route("/keuangan", methods=["GET", "POST"])
@login_required
def keuangan():
    if request.method == "POST":
        tanggal = (request.form.get("tanggal") or "").strip()
        keterangan = (request.form.get("keterangan") or "").strip()
        tipe = (request.form.get("tipe") or "Masuk").strip()
        try:
            jumlah = int(request.form.get("jumlah", 0))
        except (TypeError, ValueError):
            jumlah = 0

        file = request.files.get("bukti")
        image_url = None
        if file and file.filename:
            image_url = _upload_bukti_ke_github(file)
            if not image_url:
                flash(
                    "Bukti gagal diupload ke GitHub, transaksi tetap dicoba disimpan.",
                    "error",
                )

        try:
            new_entry = Keuangan(
                tanggal=tanggal or "-",
                keterangan=keterangan or "-",
                tipe=tipe,
                jumlah=jumlah,
                bukti=image_url,
            )
            db.session.add(new_entry)
            db.session.commit()
            flash("Catatan keuangan berhasil disimpan.", "success")
        except Exception as exc:
            db.session.rollback()
            print(f"ERROR SIMPAN KEUANGAN: {exc!r}")
            flash("Gagal menyimpan catatan keuangan.", "error")
        return redirect(url_for("keuangan"))

    daftar_keuangan = Keuangan.query.order_by(Keuangan.id.desc()).all()
    total_masuk = sum(x.jumlah for x in daftar_keuangan if x.tipe == "Masuk")
    total_keluar = sum(x.jumlah for x in daftar_keuangan if x.tipe == "Keluar")
    saldo_akhir = total_masuk - total_keluar

    return render_template(
        "keuangan.html",
        daftar=daftar_keuangan,
        masuk=total_masuk,
        keluar=total_keluar,
        saldo=saldo_akhir,
    )


@app.route("/keuangan/hapus/<int:keu_id>")
@login_required
def hapus_keuangan(keu_id):
    target = Keuangan.query.get_or_404(keu_id)
    try:
        db.session.delete(target)
        db.session.commit()
        flash("Catatan keuangan berhasil dihapus.", "success")
    except Exception as exc:
        db.session.rollback()
        print(f"ERROR HAPUS KEUANGAN: {exc!r}")
        flash("Gagal menghapus catatan keuangan.", "error")
    return redirect(url_for("keuangan"))


if __name__ == "__main__":
    app.run(debug=True)
