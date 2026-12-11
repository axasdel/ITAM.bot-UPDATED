"""Serve Campus behind an HTTPS reverse proxy."""
import hashlib
import hmac
import json
import os
import socket
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parent
DB = os.getenv("CAMPUS_DB", str(ROOT / "campus.sqlite3"))
TOKEN = os.getenv("BOT_TOKEN", "")
DEMO = os.getenv("CAMPUS_DEMO") == "1"
CURATORS = {item.strip() for item in os.getenv("CAMPUS_CURATORS", "").split(",")}
INSTANCE = os.getenv("CAMPUS_INSTANCE", "")
COURSES = {"design", "ml", "python", "startup", "analytics", "media"}
LESSONS = 3
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def identity(init_data):
    if DEMO and not init_data:
        return "demo", "Студент Campus", None, None
    if not TOKEN or not init_data or len(init_data) > 8192:
        raise ValueError("Откройте Campus в Telegram.")
    pairs = parse_qsl(init_data, strict_parsing=True, max_num_fields=32)
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Повторяющиеся поля Telegram.")
    signature = fields.pop("hash", "")
    check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected) or not 0 <= time.time() - int(fields["auth_date"]) <= 86400:
        raise ValueError("Сессия устарела. Откройте Campus заново.")
    user = json.loads(fields["user"])
    if not isinstance(user, dict) or type(user.get("id")) is not int or user["id"] <= 0:
        raise ValueError("Некорректный профиль Telegram.")
    name = " ".join(filter(None, (user["first_name"], user.get("last_name"))))
    username = user.get("username")
    photo = user.get("photo_url")
    if photo:
        avatar = urlsplit(photo)
        if avatar.scheme != "https" or not avatar.hostname or avatar.username or avatar.password:
            photo = None
    return str(user["id"]), name, username, photo


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS students (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, theme TEXT NOT NULL DEFAULT 'base',
                registered INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS courses (
                student TEXT NOT NULL, course TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (student, course)
            );
            CREATE TABLE IF NOT EXISTS submissions (
                student TEXT NOT NULL, course TEXT NOT NULL, body TEXT NOT NULL, grade INTEGER,
                feedback TEXT, PRIMARY KEY (student, course)
            );
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS applications (
                team INTEGER NOT NULL, student TEXT NOT NULL, PRIMARY KEY (team, student)
            );
            CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY, body TEXT NOT NULL
            );
        """)


def state(db, student, curator):
    profile = dict(db.execute("SELECT * FROM students WHERE id=?", (student,)).fetchone())
    profile.update(
        curator=curator,
        courses={row["course"]: row["progress"] for row in db.execute(
            "SELECT course, progress FROM courses WHERE student=?", (student,)
        )},
        submissions=[dict(row) for row in db.execute(
            "SELECT course, body, grade, feedback FROM submissions WHERE student=?", (student,)
        )],
        teams=[dict(row) for row in db.execute("""
            SELECT teams.*, students.name AS captain,
                   EXISTS(SELECT 1 FROM applications WHERE team=teams.id AND student=?) AS applied
            FROM teams JOIN students ON students.id=teams.owner ORDER BY teams.id DESC
        """, (student,))],
        announcements=[row["body"] for row in db.execute("SELECT body FROM announcements ORDER BY id DESC")],
    )
    for team in profile["teams"]:
        if team["owner"] == student:
            team["applicants"] = [row["name"] for row in db.execute("""
                SELECT students.name FROM applications JOIN students ON students.id=applications.student
                WHERE applications.team=? ORDER BY students.name
            """, (team["id"],))]
    if curator:
        profile["students"] = [dict(row) for row in db.execute("""
            SELECT c.student, s.name, c.course, c.progress, w.body, w.grade, w.feedback
            FROM courses c JOIN students s ON s.id=c.student
            LEFT JOIN submissions w ON w.student=c.student AND w.course=c.course
            ORDER BY c.course, s.name
        """)]
    return profile


def required_text(data, key, limit):
    value = data.get(key)
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ValueError(f"Заполните поле. Максимум {limit} символов.")
    return value.strip()


def change(db, student, curator, data):
    action, course = data.get("action"), data.get("course")
    if action == "enroll" and course in COURSES:
        db.execute("INSERT OR IGNORE INTO courses(student, course) VALUES (?, ?)", (student, course))
    elif action == "theme":
        if course != "base" and not db.execute(
            "SELECT 1 FROM courses WHERE student=? AND course=?", (student, course)
        ).fetchone():
            raise ValueError("Сначала запишитесь на курс.")
        db.execute("UPDATE students SET theme=? WHERE id=?", (course, student))
    elif action == "lesson":
        step = data.get("step")
        if type(step) is not int or not 1 <= step <= LESSONS or not db.execute(
            "UPDATE courses SET progress=? WHERE student=? AND course=? AND progress=?",
            (step, student, course, step - 1),
        ).rowcount:
            raise ValueError("Уроки нужно проходить по порядку.")
    elif action == "submit":
        if not db.execute("SELECT 1 FROM courses WHERE student=? AND course=? AND progress=?",
                          (student, course, LESSONS)).fetchone():
            raise ValueError("Сначала завершите уроки.")
        body = required_text(data, "body", 3000)
        if not db.execute("""
            INSERT INTO submissions(student, course, body) VALUES (?, ?, ?)
            ON CONFLICT(student, course) DO UPDATE SET body=excluded.body
            WHERE submissions.grade IS NULL
        """, (student, course, body)).rowcount:
            raise ValueError("Работа уже оценена.")
    elif action == "register":
        db.execute("UPDATE students SET registered=1 WHERE id=?", (student,))
    elif action in {"team", "apply"}:
        if not db.execute("SELECT registered FROM students WHERE id=?", (student,)).fetchone()[0]:
            raise ValueError("Сначала зарегистрируйтесь на хакатон.")
        if action == "team":
            db.execute("INSERT INTO teams(owner, name, description) VALUES (?, ?, ?)", (
                student, required_text(data, "name", 60), required_text(data, "description", 500)
            ))
        elif not db.execute("""
            INSERT OR IGNORE INTO applications(team, student)
            SELECT id, ? FROM teams WHERE id=? AND owner<>?
        """, (student, data.get("team"), student)).rowcount:
            raise ValueError("Заявка уже отправлена или команда недоступна.")
    elif curator and action == "grade":
        grade = data.get("grade")
        if type(grade) is not int or not 0 <= grade <= 100:
            raise ValueError("Укажите целое число от 0 до 100.")
        if not db.execute("UPDATE submissions SET grade=?, feedback=? WHERE student=? AND course=?", (
            grade, required_text(data, "feedback", 2000), data.get("student"), course
        )).rowcount:
            raise ValueError("Работа недоступна.")
    elif curator and action == "announce":
        db.execute("INSERT INTO announcements(body) VALUES (?)", (required_text(data, "body", 2000),))
    else:
        raise ValueError("Действие недоступно.")


class CampusHandler(BaseHTTPRequestHandler):
    def respond(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if INSTANCE:
            self.send_header("X-Campus-Instance", INSTANCE)
        self.end_headers()
        self.wfile.write(content)

    def json(self, status, data):
        self.respond(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            self.json(200, {"app": "itam-campus", "instance": INSTANCE})
            return
        entry = FILES.get(path)
        if entry is None:
            self.send_error(404)
            return
        file, mime = entry
        self.respond(200, (ROOT / file).read_bytes(), mime)

    def do_POST(self):
        if self.path != "/api":
            self.send_error(404)
            return
        try:
            student, name, username, photo_url = identity(self.headers.get("X-Telegram-Init-Data", ""))
        except (ValueError, TypeError, KeyError):
            self.json(401, {"error": "Откройте Campus из бота в Telegram."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16000:
                raise ValueError("Некорректный размер запроса.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Некорректный запрос.")
            curator = student in CURATORS or (DEMO and student == "demo")
            with connect() as db:
                db.execute("""
                    INSERT INTO students(id, name) VALUES (?, ?)
                    ON CONFLICT(id) DO UPDATE SET name=excluded.name
                """, (student, name))
                if data:
                    change(db, student, curator, data)
                profile = state(db, student, curator)
                profile.update(username=username, photo_url=photo_url)
            self.json(200, profile)
        except (ValueError, TypeError, sqlite3.InterfaceError, sqlite3.ProgrammingError) as error:
            self.json(400, {"error": str(error) if isinstance(error, ValueError) else "Некорректный запрос."})


class CampusServer(ThreadingHTTPServer):
    def server_bind(self):
        if os.name == "nt":
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


if __name__ == "__main__":
    if not TOKEN and not DEMO:
        raise SystemExit("Set BOT_TOKEN or use CAMPUS_DEMO=1 for a local preview.")
    initialize()
    with CampusServer(("127.0.0.1", int(os.getenv("CAMPUS_PORT", "8080"))), CampusHandler) as server:
        server.serve_forever()
