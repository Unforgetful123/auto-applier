"""Single-owner model. Separate table names isolate older unverified history."""

from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
from flask import current_app
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
IST = timezone(timedelta(hours=5, minutes=30))


def now():
    return datetime.now(IST).replace(tzinfo=None)


def lock(data):
    return Fernet(current_app.config["DATA_KEY"]).encrypt(data)


def unlock(data):
    return Fernet(current_app.config["DATA_KEY"]).decrypt(data)


class Site(db.Model):
    __tablename__ = "aa_sources"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(32), nullable=False)
    url = db.Column(db.Text, unique=True, nullable=False)
    account = db.Column(db.Text, default="")
    secret = db.Column(db.LargeBinary)
    enabled = db.Column(db.Boolean, default=True)
    auto = db.Column(db.Boolean, default=False)
    resume_id = db.Column(db.Integer)
    last = db.Column(db.DateTime)
    message = db.Column(db.Text, default="Ready for first scan")


class Resume(db.Model):
    __tablename__ = "aa_documents"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Text)
    blob = db.Column(db.LargeBinary, nullable=False)
    skills = db.Column(db.JSON)
    created = db.Column(db.DateTime, default=now)


class Settings(db.Model):
    __tablename__ = "aa_preferences"
    id = db.Column(db.Integer, primary_key=True)
    resume_id = db.Column(db.Integer)
    roles = db.Column(
        db.Text,
        default="React Developer, Frontend Developer, React Native Developer, Full Stack Developer, Node.js Developer, Frontend Engineer",
    )
    locations = db.Column(db.Text, default="Mumbai, Navi Mumbai")
    remote = db.Column(db.Text, default="India, Worldwide, Anywhere")
    exclude = db.Column(
        db.Text, default="senior, principal, staff, lead, architect, intern, manager"
    )
    years = db.Column(db.Integer, default=2)
    floor = db.Column(db.Integer, default=0)
    cutoff = db.Column(db.Integer, default=70)
    cap = db.Column(db.Integer, default=2)
    note = db.Column(db.Text, default="")
    email = db.Column(db.Text, default="")
    mailkey = db.Column(db.LargeBinary)
    alerts = db.Column(db.Boolean, default=False)
    scheduled = db.Column(db.Boolean, default=False)
    reports = db.Column(db.Boolean, default=False)
    live = db.Column(db.Boolean, default=False)
    mail_status = db.Column(db.Text, default="No report sent yet")
    scan_status = db.Column(db.Text, default="No scan yet")
    last_scan = db.Column(db.DateTime)


class Job(db.Model):
    __tablename__ = "aa_jobs"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(64), unique=True, nullable=False)
    source_id = db.Column(db.Integer, index=True)
    source = db.Column(db.Text)
    title = db.Column(db.Text)
    company = db.Column(db.Text)
    location = db.Column(db.Text)
    url = db.Column(db.Text)
    detail = db.Column(db.JSON)
    document = db.Column(db.Text)
    score = db.Column(db.Integer)
    reason = db.Column(db.Text)
    status = db.Column(db.String(20), index=True)
    created = db.Column(db.DateTime, default=now)
    changed = db.Column(db.DateTime, default=now, index=True)
    attempted = db.Column(db.DateTime)
    reference = db.Column(db.Text, default="")


class Guard(db.Model):
    __tablename__ = "aa_guards"
    key = db.Column(db.String(120), primary_key=True)
    until = db.Column(db.DateTime, nullable=False)
    owner = db.Column(db.String(64), nullable=False)


def prefs():
    return db.session.get(Settings, 1)
