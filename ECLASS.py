"""
E-Class: a small Moodle-style online learning platform (Flask + SQLite).

Run:      python app.py          -> http://127.0.0.1:5000
Login:    demo@example.com / demo123
Test:     python -m pytest -q
"""
import os
import secrets
import sqlite3
import time
from functools import wraps

import click
from flask import (Flask, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from jinja2 import DictLoader
from werkzeug.security import check_password_hash, generate_password_hash

ONLINE_WINDOW = 5 * 60      # "online" = active in the last 5 minutes
MAX_BEAT_GAP = 60           # max seconds credited per heartbeat (anti-cheat)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student',
    last_seen REAL,
    last_beat REAL
);
CREATE TABLE IF NOT EXISTS courses(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    announcement TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS enrollments(
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    PRIMARY KEY(user_id, course_id)
);
CREATE TABLE IF NOT EXISTS course_starts(
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    started_at REAL NOT NULL,
    PRIMARY KEY(user_id, course_id)
);
CREATE TABLE IF NOT EXISTS hidden_courses(
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    PRIMARY KEY(user_id, course_id)
);
CREATE TABLE IF NOT EXISTS sections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS activities(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section_id INTEGER NOT NULL REFERENCES sections(id),
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'resource',
    url TEXT NOT NULL DEFAULT '#',
    position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS completions(
    user_id INTEGER NOT NULL REFERENCES users(id),
    activity_id INTEGER NOT NULL REFERENCES activities(id),
    PRIMARY KEY(user_id, activity_id)
);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    starts_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS time_spent(
    user_id INTEGER NOT NULL REFERENCES users(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    seconds INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(user_id, course_id)
);
"""

ANNOUNCEMENT = """<p><strong>Dear Participants,</strong></p>
<p><strong>Note - we request you to watch the live session on our YouTube channel
(<a href="https://youtube.com/channel/iirsoutreachdehradun">youtube.com/channel/iirsoutreachdehradun</a>).</strong></p>
<p>We are delighted to welcome you to the IIRS Outreach Programme on
<strong>"AI/ML for Geodata Analytics"</strong>, being organized by the
<strong>Indian Institute of Remote Sensing (IIRS), ISRO</strong>, from
<strong>03&ndash;14 August 2026 in online mode</strong>.</p>
<p>This programme is designed to provide an overview of Artificial Intelligence and
Machine Learning techniques for geospatial data analytics, remote sensing, and GIS
applications. During the programme, you will have the opportunity to learn from experts
across ISRO centres and gain valuable knowledge through interactive sessions.</p>
<p>We encourage you to actively participate in all sessions and complete the assessments.</p>
<p>We wish you a successful and enriching learning experience.</p>
<p>Best Wishes,<br>Course Coordinators</p>"""

SEED_SECTIONS = [
    ("Course Brochure", [("Brochure", "file")]),
    ("Course Schedule", [("Schedule", "file")]),
    ("Course Guidelines", [("Course Guidelines", "file")]),
    ("Live Lecture", [
        ("GIS Data analytics by Dr. Hari...", "video"),
        ("Image Processing Methods b...", "video"),
        ("Foundation Models for Geod...", "video"),
        ("Overview of Spatial Data Scie...", "video"),
        ("Python for Image Processing ...", "video"),
        ("Machine Learning for geospa...", "video"),
    ]),
]

ADDITIONAL_SEED_COURSES = [
    ("Artificial Intelligence (AI)", "Explore the foundations and practical uses of AI.",
     [("AI foundations", [("Introduction to AI", "resource"),
                          ("Machine learning overview", "video")])]),
    ("AWS Cloud Computing", "Learn the fundamentals of cloud computing with AWS.",
     [("Cloud foundations", [("Cloud computing concepts", "resource"),
                             ("AWS core services", "video")])]),
    ("Python Programming", "Build programming skills with Python, from the basics onward.",
     [("Python basics", [("Python syntax and data types", "resource"),
                         ("Functions and problem solving", "video")])]),
    ("Java Programming", "Learn core Java concepts and object-oriented programming.",
     [("Java basics", [("Java syntax and variables", "resource"),
                       ("Object-oriented programming", "video")])]),
]


# --------------------------------------------------------------------------- #
# Templates (kept inline so the whole project is a single runnable file)
# --------------------------------------------------------------------------- #
TEMPLATES = {
"base.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{% block title %}E-Class{% endblock %}</title>
<style>
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",Roboto,Arial,sans-serif;background:#f1f1f1;color:#1d2125}
body.catalog-page{background:#4a3568}
a{color:inherit}
.topbar{height:64px;background:#fff;box-shadow:0 2px 4px rgba(0,0,0,.15);display:flex;
  align-items:center;padding:0 20px;gap:22px;position:sticky;top:0;z-index:10}
.brand{font-weight:800;letter-spacing:3px;color:#1e5fa8;font-size:20px;text-decoration:none}
.brand small{display:block;font-size:8px;letter-spacing:0;color:#222}
.topbar nav a{text-decoration:none;margin-right:16px;color:#333}
.topbar nav a:hover{text-decoration:underline}
.spacer{flex:1}
.avatar{width:40px;height:40px;border-radius:50%;background:#e9ecef;display:inline-flex;
  align-items:center;justify-content:center;font-size:14px;font-weight:600}
.btn{background:#0f6cbf;color:#fff;border:0;padding:9px 16px;border-radius:4px;cursor:pointer;
  font-size:15px;text-decoration:none;display:inline-block}
.btn.link{background:none;color:#0f6cbf;padding:0}
.flash{background:#fff3cd;padding:10px 16px;margin:12px 20px;border-radius:4px}
.container{max-width:1000px;margin:30px auto;padding:0 20px}
.card{background:#fff;border:1px solid #dee2e6;border-radius:6px;padding:22px;margin-bottom:18px}
.account-details{margin:0}
.account-details div{display:grid;grid-template-columns:minmax(130px,1fr) 2fr;gap:12px;
  padding:12px 0;border-top:1px solid #eee}
.account-details div:first-child{border-top:0}
.account-details dt{font-weight:600}
.account-details dd{margin:0;overflow-wrap:anywhere}
.card h3{margin-top:0;font-weight:400;color:#555}
.auth{max-width:380px;margin:70px auto}
.auth input{width:100%;padding:10px;margin:6px 0 14px;border:1px solid #bbb;border-radius:4px}
.progress{height:8px;background:#e9ecef;border-radius:4px;overflow:hidden;margin-top:10px}
.progress>div{height:100%;background:#198754}
/* course layout */
.layout{display:flex;min-height:calc(100vh - 64px)}
.drawer{width:350px;background:#f1f1f1;border-right:1px solid #ddd;padding:16px 14px;
  overflow-y:auto;max-height:calc(100vh - 64px);position:sticky;top:64px}
.drawer h4{margin:16px 0 6px;font-size:17px}
.drawer a{display:flex;align-items:center;gap:10px;padding:7px 4px;text-decoration:none;font-size:16px}
.drawer a:hover{background:#e6e6e6}
.tick{width:20px;height:20px;border-radius:50%;border:2px solid #aaa;display:inline-block;flex:none}
.tick.done{background:#2fa84f;border-color:#2fa84f;position:relative}
.tick.done::after{content:"\\2713";color:#fff;font-size:12px;position:absolute;left:3px;top:-1px}
.main{flex:1;padding:30px 30px 60px;min-width:0}
.main h1{font-size:34px;margin:0 0 28px}
.section{background:#fff;border:1px solid #dee2e6;margin-bottom:16px;padding:20px 28px}
.section>h2{font-size:22px;margin:0 0 14px;font-weight:400}
.section ul{list-style:none;padding:0;margin:0}
.section li{padding:10px 0;border-top:1px solid #eee;display:flex;gap:12px;align-items:center}
.section li .tick{cursor:pointer}
.announce{font-family:"Times New Roman",serif;color:#444;line-height:1.5}
.announce strong{color:#222}
.side{width:390px;padding:20px 16px;background:#e9e9e9}
.side .card h3{font-size:24px}
.center{text-align:center}
.admin-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:18px}
.admin-card h2,.admin-form h3{margin-top:0}
.admin-form label{display:block;margin:12px 0;font-weight:600}
.admin-form input,.admin-form textarea,.admin-form select{display:block;width:100%;margin-top:5px;
  padding:9px;border:1px solid #bbb;border-radius:4px;font:inherit}
.admin-form textarea{min-height:100px;resize:vertical}
.admin-form button{margin-top:8px}
.admin-item{border-top:1px solid #eee;padding:16px 0}
.admin-item:first-child{border-top:0}
</style></head>
<body class="{{ 'catalog-page' if request.endpoint in ('dashboard', 'my_courses') else '' }}">
<header class="topbar">
  <a class="brand" href="{{ url_for('dashboard') }}">E-CLASS<small>ELECTRONIC COLLABORATIVE LEARNING<br>AND KNOWLEDGE SHARING SYSTEM</small></a>
  <nav>
    <a href="{{ url_for('index') }}">Home</a>
    <a href="{{ url_for('info') }}">Info</a>
    {% if user %}<a href="{{ url_for('dashboard') }}">Dashboard</a>
    <a href="{{ url_for('my_courses') }}">My courses</a>
    {% if user["role"] == "admin" %}<a href="{{ url_for('admin') }}">Admin</a>{% endif %}{% endif %}
  </nav>
  <span class="spacer"></span>
  {% if user %}
    <span class="avatar" title="{{ user.name }}">{{ user.name|initials }}</span>
    <form method="post" action="{{ url_for('logout') }}" style="margin:0">
      <button class="btn link" type="submit">Log out</button></form>
  {% else %}<a class="btn" href="{{ url_for('login') }}" target="_self">Log in</a>{% endif %}
</header>
{% for m in get_flashed_messages() %}<div class="flash">{{ m }}</div>{% endfor %}
{% block body %}{% endblock %}
</body></html>""",

"login.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>E-Class | Log in</title>
<style>
*{box-sizing:border-box}
body{min-height:100vh;margin:0;padding:clamp(18px,7vh,58px) 20px;
  display:grid;place-items:center;font-family:"Segoe UI",Roboto,Arial,sans-serif;color:#f8f5ff;
  background:
    radial-gradient(circle at 5% 10%,#f274b4 0 34px,transparent 36px),
    radial-gradient(circle at 71% 8%,#f7ad5e 0 48px,transparent 50px),
    radial-gradient(circle at 96% 42%,#e968aa 0 31px,transparent 33px),
    repeating-linear-gradient(148deg,transparent 0 150px,rgba(244,147,198,.34) 151px 153px,transparent 154px 242px),
    #4a3568}
.login-shell{width:min(1120px,100%);min-height:min(700px,calc(100vh - 14vh));padding:24px clamp(24px,4vw,58px) 44px;
  border:1px solid rgba(255,255,255,.07);border-radius:14px;background:#281e45;
  box-shadow:0 14px 28px rgba(24,12,43,.38)}
.login-header{display:flex;align-items:center;justify-content:space-between;min-height:54px}
.login-brand{font-size:17px;font-weight:800;letter-spacing:3px;color:#fff;text-decoration:none}
.login-header nav{display:flex;gap:26px}
.login-header nav a{color:#c9c2d8;text-decoration:none;font-size:14px}
.login-header nav a:hover{color:#fff}
.login-layout{min-height:500px;display:grid;grid-template-columns:1fr minmax(300px,.8fr);
  align-items:center;gap:clamp(32px,8vw,100px)}
.login-intro h1{font-size:clamp(2.8rem,6vw,5rem);line-height:1.02;letter-spacing:-2px;margin:8px 0 16px}
.login-intro p{max-width:440px;color:#c9c2d8;line-height:1.7}
.login-eyebrow{color:#f08ac1!important;font-size:12px;font-weight:700;letter-spacing:2px;text-transform:uppercase}
.login-card{padding:clamp(24px,4vw,42px);border:1px solid rgba(255,255,255,.1);border-radius:12px;
  background:#332653;box-shadow:0 12px 28px rgba(0,0,0,.18)}
.login-card h2{margin:0 0 8px;font-size:26px}
.login-card>p{margin:0 0 22px;color:#c9c2d8}
.login-card label{display:block;margin:14px 0;color:#e4def0;font-size:14px}
.login-card input{width:100%;margin-top:7px;padding:12px;border:1px solid #665786;border-radius:6px;
  background:#281e45;color:#fff;font:inherit}
.login-card input:focus{outline:2px solid #ed78b6;border-color:transparent}
.login-button{width:100%;min-height:44px;margin-top:8px;border:0;border-radius:999px;color:#fff;
  font-family:inherit;font-size:14px;font-weight:700;cursor:pointer;
  background:linear-gradient(105deg,#f05ba5,#ffad58)}
.login-links{margin-top:18px!important;text-align:center;font-size:14px}
.login-links a{color:#ff9acb;text-decoration:none}
.login-alert{margin:12px 0;padding:10px 12px;border-radius:6px;background:#5a3154;color:#ffe1ee;font-size:14px}
@media(max-width:720px){
  body{padding:14px}
  .login-shell{min-height:calc(100vh - 28px);padding:16px 20px 28px}
  .login-layout{min-height:0;grid-template-columns:1fr;gap:24px;padding-top:35px}
  .login-intro{text-align:center}
  .login-intro p{margin-left:auto;margin-right:auto}
  .login-intro h1{font-size:clamp(2.6rem,12vw,4rem)}
  .login-card{width:min(460px,100%);margin:0 auto}
}
@media(max-width:420px){.login-header nav{gap:14px}.login-header nav a{font-size:13px}}
</style></head>
<body>
<div class="login-shell">
  <header class="login-header">
    <a class="login-brand" href="{{ url_for('index') }}">E-CLASS</a>
    <nav aria-label="Main navigation">
      <a href="{{ url_for('index') }}">Home</a>
      <a href="{{ url_for('register') }}">Create account</a>
      <a href="{{ url_for('info') }}">Info</a>
    </nav>
  </header>
  <main class="login-layout">
    <section class="login-intro">
      <p class="login-eyebrow">Learn without limits</p>
      <h1>Welcome<br>back</h1>
      <p>Sign in to continue your courses and pick up where you left off.</p>
    </section>
    <section class="login-card">
      <h2>Log in</h2><p>Enter your account details to continue.</p>
      {% for message in get_flashed_messages() %}<div class="login-alert">{{ message }}</div>{% endfor %}
      <form method="post" target="_self">
        <label>Email<input name="email" type="email" autocomplete="username" required autofocus></label>
        <label>Password<input name="password" type="password" autocomplete="current-password" required></label>
        <button class="login-button" type="submit">Log in</button>
      </form>
      <p class="login-links">New to E-Class? <a href="{{ url_for('register') }}" target="_self">Create account</a></p>
    </section>
  </main>
</div>
</body></html>""",

"register.html": """{% extends "base.html" %}{% block title %}Register{% endblock %}
{% block body %}<div class="card auth"><h2>Create account</h2>
<form method="post">
<label>Full name<input name="name" required></label>
<label>Email<input name="email" type="email" required></label>
<label>Password (min 6 chars)<input name="password" type="password" minlength="6" required></label>
<label>Administrator key (optional)<input name="admin_key" type="password"
  autocomplete="off" placeholder="Leave blank for a student account"></label>
<button class="btn" type="submit">Register</button></form></div>{% endblock %}""",

"home.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>E-Class | Online education</title>
<style>
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;font-family:"Segoe UI",Roboto,Arial,sans-serif}
.landing-page{min-height:100vh;padding:clamp(22px,8vh,64px) 20px 28px;
  display:flex;justify-content:center;color:#f8f5ff;
  background:
    radial-gradient(circle at 5% 10%,#f274b4 0 34px,transparent 36px),
    radial-gradient(circle at 71% 8%,#f7ad5e 0 48px,transparent 50px),
    radial-gradient(circle at 96% 42%,#e968aa 0 31px,transparent 33px),
    radial-gradient(circle at 48% 103%,#f3a34f 0 43px,transparent 45px),
    repeating-linear-gradient(148deg,transparent 0 150px,rgba(244,147,198,.34) 151px 153px,transparent 154px 242px),
    #4a3568}
.landing-shell{position:relative;z-index:1;width:min(1200px,100%);
  min-height:min(780px,calc(100vh - clamp(60px,14vh,120px)));
  padding:20px clamp(24px,4vw,58px) 36px;border:1px solid rgba(255,255,255,.07);
  border-radius:14px;background:#281e45;box-shadow:0 14px 28px rgba(24,12,43,.38);
  display:flex;flex-direction:column}
.site-header{display:flex;align-items:center;gap:26px;min-height:54px}
.menu-toggle{width:34px;height:34px;display:grid;align-content:center;gap:5px;
  padding:5px;border:0;background:transparent;cursor:pointer}
.menu-toggle span{height:2px;width:22px;background:#c9c1dc;border-radius:2px}
.site-nav{margin-left:auto;display:flex;align-items:center;gap:clamp(16px,3vw,36px)}
.site-nav a{color:#c9c2d8;text-decoration:none;font-size:14px;white-space:nowrap;
  padding:8px 0;border-bottom:2px solid transparent}
.site-nav a:hover,.site-nav a:focus-visible{color:#fff;border-bottom-color:#ee78bd}
.site-nav .nav-login{color:#fff}
.hero{flex:1;display:grid;grid-template-columns:minmax(0,.92fr) minmax(0,1.08fr);
  align-items:center;gap:clamp(18px,4vw,54px);padding-top:18px}
.hero-copy{max-width:490px}
.eyebrow{margin:0 0 14px;color:#f08ac1;font-size:12px;font-weight:700;
  letter-spacing:2px;text-transform:uppercase}
.hero h1{margin:0 0 18px;font-size:clamp(2.5rem,5.6vw,5rem);line-height:1.02;
  letter-spacing:-2px;color:#fff}
.welcome{max-width:430px;margin:0 0 25px;color:#c9c2d8;font-size:14px;line-height:1.7}
.get-started{display:inline-flex;align-items:center;justify-content:center;
  min-height:44px;padding:0 22px;border-radius:999px;color:#fff;text-decoration:none;
  font-size:14px;font-weight:700;background:linear-gradient(105deg,#f05ba5,#ffad58);
  box-shadow:0 7px 18px rgba(235,95,164,.22);transition:transform .18s ease,filter .18s ease}
.get-started:hover{transform:translateY(-2px);filter:brightness(1.08)}
.hero-art{width:100%;max-width:570px;margin:0;justify-self:center}
.hero-art svg{display:block;width:100%;height:auto;overflow:visible}
.contact-section{margin-top:auto;padding:clamp(36px,6vh,60px) 0 8px;
  border-top:1px solid rgba(255,255,255,.12)}
.contact-section h2{margin:0 0 16px;color:#fff;font-size:22px}
.contact-details{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.contact-details article{padding:16px;border:1px solid rgba(255,255,255,.1);border-radius:8px;
  background:#30234f}
.contact-details h3{margin:0 0 8px;color:#f08ac1;font-size:13px;text-transform:uppercase;
  letter-spacing:1px}
.contact-details p{margin:0;color:#e3ddec;font-size:14px;overflow-wrap:anywhere}
@media(max-width:720px){
  .landing-page{padding:16px 14px}
  .landing-shell{min-height:calc(100vh - 32px);padding:16px 20px 24px}
  .site-header{position:relative}
  .site-nav{display:none;position:absolute;z-index:2;top:48px;left:0;right:0;
    margin:0;padding:16px 20px;border:1px solid rgba(255,255,255,.1);border-radius:10px;
    background:#332653;box-shadow:0 12px 24px rgba(0,0,0,.24);
    align-items:flex-start;flex-direction:column;gap:8px}
  .site-nav.is-open{display:flex}
  .hero{grid-template-columns:1fr;gap:14px;padding-top:30px}
  .hero-copy{text-align:center;margin:0 auto}
  .hero h1{font-size:clamp(2.8rem,12vw,4.2rem)}
  .welcome{margin-left:auto;margin-right:auto}
  .hero-art{max-width:430px}
  .contact-details{grid-template-columns:1fr}
}
@media(max-width:420px){
  .landing-page{padding:10px}
  .landing-shell{min-height:calc(100vh - 20px);padding:14px 16px 20px}
  .hero{padding-top:20px}
  .hero-art{width:112%;margin-left:-6%}
}
</style></head>
<body class="landing-page">
<div class="landing-shell">
  <header class="site-header">
    <button class="menu-toggle" type="button" aria-label="Toggle navigation"
            aria-controls="primary-nav" aria-expanded="false">
      <span></span><span></span><span></span>
    </button>
    <nav class="site-nav" id="primary-nav" aria-label="Main navigation">
      <a href="#home">Home</a>
      <a href="{{ url_for('about') }}">About us</a>
      <a href="{{ url_for('info') }}">Info</a>
      <a href="#contact">Contact us</a>
      {% if user %}<a class="nav-login" href="{{ url_for('admin') if user["role"] == "admin" else url_for('dashboard') }}">
        {{ "Admin" if user["role"] == "admin" else "Dashboard" }}</a>{% endif %}
    </nav>
  </header>
  <main class="hero" id="home">
    <section class="hero-copy">
      <p class="eyebrow">Learn without limits</p>
      <h1>Online<br>education</h1>
      <p class="welcome">Welcome to online learning program. Explore your courses,
        learn at your own pace, and take the next step toward your goals.</p>
      <a class="get-started" href="{{ (url_for('admin') if user['role'] == 'admin' else url_for('dashboard')) if user else url_for('login') }}">
        {{ ("Admin panel" if user["role"] == "admin" else "Go to dashboard") if user else "Get started" }}
      </a>
    </section>
    <figure class="hero-art" aria-label="Illustration of online learning">
      <svg viewBox="0 0 560 440" role="img" aria-label="A learner studying with a digital course">
        <defs>
          <linearGradient id="screen" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#6350a0"/><stop offset="1" stop-color="#40316e"/>
          </linearGradient>
          <linearGradient id="accent" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stop-color="#fa67ae"/><stop offset="1" stop-color="#ffb356"/>
          </linearGradient>
          <linearGradient id="page" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#e9e2f5"/>
          </linearGradient>
        </defs>
        <ellipse cx="288" cy="388" rx="211" ry="24" fill="#17112d" opacity=".55"/>
        <circle cx="453" cy="99" r="43" fill="#614b92"/>
        <circle cx="453" cy="91" r="35" fill="url(#accent)"/>
        <circle cx="453" cy="91" r="26" fill="#f6e8fa"/>
        <path d="M453 70v22l14 10" fill="none" stroke="#573d78" stroke-width="5" stroke-linecap="round"/>
        <circle cx="453" cy="91" r="4" fill="#573d78"/>

        <g transform="rotate(-8 105 170)">
          <rect x="43" y="139" width="104" height="76" rx="9" fill="#46336f"/>
          <rect x="49" y="132" width="104" height="76" rx="9" fill="url(#accent)"/>
          <rect x="60" y="145" width="31" height="48" rx="4" fill="#fff0f8"/>
          <path d="M101 151h39M101 162h33M101 173h25" stroke="#fff" stroke-width="5" stroke-linecap="round"/>
          <path d="M64 181l9-13 9 13z" fill="#f3a454"/>
        </g>

        <rect x="161" y="61" width="232" height="267" rx="20" fill="#463676"/>
        <rect x="177" y="78" width="200" height="231" rx="11" fill="url(#page)"/>
        <rect x="193" y="96" width="168" height="22" rx="6" fill="#e9e1f3"/>
        <circle cx="205" cy="107" r="4" fill="#f27ab8"/>
        <path d="M218 107h57" stroke="#9382b1" stroke-width="4" stroke-linecap="round"/>
        <rect x="194" y="132" width="105" height="81" rx="8" fill="url(#screen)"/>
        <path d="M237 153l25 18-25 18z" fill="#fff"/>
        <rect x="308" y="132" width="53" height="35" rx="6" fill="#f9d5e9"/>
        <path d="M318 143h32M318 153h23" stroke="#d17ba9" stroke-width="4" stroke-linecap="round"/>
        <rect x="308" y="177" width="53" height="36" rx="6" fill="#ffe2b7"/>
        <path d="M318 189h32M318 200h22" stroke="#d99a52" stroke-width="4" stroke-linecap="round"/>
        <path d="M195 230h148M195 246h125M195 262h137" stroke="#cfc5df" stroke-width="6" stroke-linecap="round"/>
        <rect x="212" y="279" width="116" height="10" rx="5" fill="#d9d0e7"/>

        <g transform="translate(0 3)">
          <path d="M220 345l-9 29h14l16-25M274 345l10 29h14l-2-36" fill="#f18fbd"/>
          <path d="M222 368h-19M288 368h18" stroke="#f4b65f" stroke-width="7" stroke-linecap="round"/>
          <path d="M230 276c-9 12-11 38-9 69 14 9 38 11 55 0l-6-61-16-13z" fill="#f075b4"/>
          <path d="M232 282l-17 28 14 8 15-22M265 283l22 21-10 11-22-17" fill="none" stroke="#f0a850" stroke-width="10" stroke-linecap="round"/>
          <circle cx="247" cy="260" r="18" fill="#f1b18d"/>
          <path d="M230 260c1-21 25-27 36-12l-2 12-8-7-10 9-16 4z" fill="#392754"/>
        </g>

        <g transform="rotate(8 424 290)">
          <path d="M371 285l68-38 62 26-67 39z" fill="#f3edf9"/>
          <path d="M371 285v68l63 28v-69z" fill="#dcd1eb"/>
          <path d="M434 312l67-39v67l-67 41z" fill="#7b67a9"/>
          <path d="M389 293l35 16M389 307l35 16M389 321l35 16" stroke="#f08abb" stroke-width="5" stroke-linecap="round"/>
          <path d="M444 321l39-23M444 336l39-23M444 351l39-23" stroke="#f8c56d" stroke-width="5" stroke-linecap="round"/>
        </g>
        <circle cx="121" cy="280" r="10" fill="#f7ad5e"/>
        <circle cx="407" cy="199" r="8" fill="#f16fad"/>
        <path d="M120 328l18-15 18 15-18 15z" fill="#665193"/>
        <path d="M143 330v27" stroke="#f5a653" stroke-width="4"/>
      </svg>
    </figure>
  </main>
  <section class="contact-section" id="contact" aria-labelledby="contact-title">
    <h2 id="contact-title">Contact us</h2>
    <div class="contact-details">
      <article><h3>Instagram</h3><p>Onlinelearning 123</p></article>
      <article><h3>Facebook</h3><p>Onlinelearning 123</p></article>
      <article><h3>Address</h3><p>Pune</p></article>
    </div>
  </section>
</div>
<script>
const menuButton = document.querySelector(".menu-toggle");
const navigation = document.querySelector("#primary-nav");
menuButton.addEventListener("click", () => {
  const isExpanded = menuButton.getAttribute("aria-expanded") === "true";
  menuButton.setAttribute("aria-expanded", String(!isExpanded));
  navigation.classList.toggle("is-open", !isExpanded);
});
navigation.addEventListener("click", event => {
  if (event.target.closest("a")) {
    menuButton.setAttribute("aria-expanded", "false");
    navigation.classList.remove("is-open");
  }
});
</script>
</body></html>""",

"about.html": """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>E-Class | About us</title>
<style>
*{box-sizing:border-box}
body{min-height:100vh;margin:0;padding:clamp(20px,8vh,64px) 20px;
  font-family:"Segoe UI",Roboto,Arial,sans-serif;color:#f8f5ff;
  background:
    radial-gradient(circle at 5% 10%,#f274b4 0 34px,transparent 36px),
    radial-gradient(circle at 71% 8%,#f7ad5e 0 48px,transparent 50px),
    radial-gradient(circle at 96% 42%,#e968aa 0 31px,transparent 33px),
    repeating-linear-gradient(148deg,transparent 0 150px,rgba(244,147,198,.34) 151px 153px,transparent 154px 242px),
    #4a3568}
.about-shell{width:min(1200px,100%);min-height:calc(100vh - clamp(40px,16vh,128px));
  margin:0 auto;padding:24px clamp(24px,5vw,64px) 48px;border:1px solid rgba(255,255,255,.07);
  border-radius:14px;background:#281e45;box-shadow:0 14px 28px rgba(24,12,43,.38)}
.about-header{display:flex;align-items:center;justify-content:space-between;min-height:54px}
.about-brand{color:#fff;font-size:17px;font-weight:800;letter-spacing:3px;text-decoration:none}
.about-header nav{display:flex;gap:clamp(16px,3vw,36px)}
.about-header nav a{padding:8px 0;border-bottom:2px solid transparent;color:#c9c2d8;
  font-size:14px;text-decoration:none}
.about-header nav a:hover,.about-header nav a:focus-visible{color:#fff;border-bottom-color:#ee78bd}
.about-main{max-width:980px;margin:clamp(48px,10vh,100px) auto 0}
.about-eyebrow{margin:0 0 14px;color:#f08ac1;font-size:12px;font-weight:700;
  letter-spacing:2px;text-transform:uppercase}
.about-main h1{max-width:760px;margin:0 0 20px;font-size:clamp(2.4rem,5vw,4.4rem);
  line-height:1.05;letter-spacing:-2px}
.about-lead{max-width:760px;margin:0;color:#c9c2d8;font-size:16px;line-height:1.8}
.about-features{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-top:42px}
.about-features article{padding:22px;border:1px solid rgba(255,255,255,.1);border-radius:10px;
  background:#30234f}
.about-features h2{margin:0 0 10px;color:#fff;font-size:17px}
.about-features p{margin:0;color:#c9c2d8;font-size:14px;line-height:1.7}
@media(max-width:700px){
  body{padding:14px}
  .about-shell{min-height:calc(100vh - 28px);padding:16px 20px 30px}
  .about-main{margin-top:54px}
  .about-features{grid-template-columns:1fr;margin-top:28px}
}
</style></head>
<body>
<div class="about-shell">
  <header class="about-header">
    <a class="about-brand" href="{{ url_for('index') }}">E-CLASS</a>
    <nav aria-label="Main navigation">
      <a href="{{ url_for('index') }}">Home</a>
      <a href="{{ url_for('about') }}">About us</a>
      <a href="{{ url_for('info') }}">Info</a>
      {% if user %}<a href="{{ url_for('admin') if user["role"] == "admin" else url_for('dashboard') }}">
        {{ "Admin" if user["role"] == "admin" else "Dashboard" }}</a>{% endif %}
    </nav>
  </header>
  <main class="about-main">
    <p class="about-eyebrow">About E-Class</p>
    <h1>A flexible place to learn and grow</h1>
    <p class="about-lead">E-Class is an online learning platform that brings courses and learning
      resources together in one place. Learners can explore subjects, study at their own pace,
      and continue from where they left off. Whether you are building technical skills or
      exploring a new topic, E-Class helps you stay organized and keep track of your progress.</p>
    <div class="about-features">
      <article><h2>Learn at your pace</h2>
        <p>Open course materials when it suits your schedule.</p></article>
      <article><h2>Explore new skills</h2>
        <p>Discover learning paths across AI, cloud, and programming.</p></article>
      <article><h2>Track progress</h2>
        <p>See completed activities and continue your started courses.</p></article>
    </div>
  </main>
</div>
</body></html>""",

"info.html": """{% extends "base.html" %}{% block title %}Your information{% endblock %}
{% block body %}<main class="container">
  <h1>Your information</h1>
  {% if user and user["role"] == "student" %}
  <section class="card">
    <h2>Student information</h2>
    <dl class="account-details">
      <div><dt>Name</dt><dd>{{ user["name"] }}</dd></div>
      <div><dt>Email</dt><dd>{{ user["email"] }}</dd></div>
    </dl>
  </section>
  {% elif user %}
  <section class="card">
    <p>Administrator account information is available in the admin panel.</p>
    <a class="btn" href="{{ url_for('admin') }}">Open admin panel</a>
  </section>
  {% else %}
  <section class="card">
    <p>Sign in to view your account information.</p>
    <a class="btn" href="{{ url_for('login') }}">Log in</a>
    <a class="btn" href="{{ url_for('register') }}">Create account</a>
  </section>
  {% endif %}
</main>{% endblock %}""",

"courses.html": """{% extends "base.html" %}{% block title %}{{ heading }}{% endblock %}
{% block body %}<div class="container"><h1>{{ heading }}</h1>
{% for c in courses %}<div class="card">
  <h2 style="margin:0"><a href="{{ url_for('course', course_id=c.id) }}">{{ c.title }}</a></h2>
  <div class="progress"><div style="width:{{ c.percent }}%"></div></div>
  <small>{{ c.done }} of {{ c.total }} activities complete ({{ c.percent }}%)</small>
  {% if heading == "My courses" %}<form method="post"
        action="{{ url_for('remove_my_course', course_id=c.id) }}" style="margin-top:14px">
    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
    <button class="btn" type="submit">Remove from My courses</button>
  </form>{% endif %}
</div>{% else %}<p>{{ "No courses started yet." if heading == "My courses" else "You are not enrolled in any course." }}</p>{% endfor %}</div>{% endblock %}""",

"admin.html": """{% extends "base.html" %}{% block title %}Administration{% endblock %}
{% block body %}<main class="container">
<h1>Administration</h1>
<p>Manage shared courses and account roles. Learners can still update their own progress.</p>
<section class="card"><h2>Platform overview</h2>
  <div class="admin-grid">
    <div><strong>{{ stats.users }}</strong> users</div>
    <div><strong>{{ stats.courses }}</strong> courses</div>
    <div><strong>{{ stats.sections }}</strong> sections</div>
    <div><strong>{{ stats.activities }}</strong> activities</div>
  </div>
</section>
<div class="admin-grid">
  <section class="card admin-card"><h2>Create a course</h2>
    <form class="admin-form" method="post" action="{{ url_for('admin_courses') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <label>Course title<input name="title" maxlength="160" required></label>
      <label>Announcement<textarea name="announcement"></textarea></label>
      <button class="btn" type="submit">Create course</button>
    </form>
  </section>
  <section class="card admin-card"><h2>Add a section</h2>
    <form class="admin-form" method="post" action="{{ url_for('admin_sections') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <label>Course<select name="course_id" required>
        {% for course in courses %}<option value="{{ course.id }}">{{ course.title }}</option>{% endfor %}
      </select></label>
      <label>Section title<input name="title" maxlength="160" required></label>
      <button class="btn" type="submit">Add section</button>
    </form>
  </section>
  <section class="card admin-card"><h2>Add an activity</h2>
    <form class="admin-form" method="post" action="{{ url_for('admin_activities') }}">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <label>Section<select name="section_id" required>
        {% for section in sections %}<option value="{{ section.id }}">{{ section.course_title }} — {{ section.title }}</option>{% endfor %}
      </select></label>
      <label>Activity title<input name="title" maxlength="160" required></label>
      <label>Type<select name="kind">
        <option value="resource">Resource</option><option value="file">File</option>
        <option value="video">Video</option><option value="quiz">Quiz</option>
        <option value="assignment">Assignment</option>
      </select></label>
      <label>Link<input name="url" type="url" placeholder="https://..."></label>
      <button class="btn" type="submit">Add activity</button>
    </form>
  </section>
</div>
<section class="card"><h2>Courses and announcements</h2>
  {% for course in courses %}<form class="admin-form admin-item" method="post"
        action="{{ url_for('admin_course_update', course_id=course.id) }}">
    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
    <h3>{{ course.title }}</h3>
    <label>Title<input name="title" value="{{ course.title }}" maxlength="160" required></label>
    <label>Announcement<textarea name="announcement">{{ course.announcement }}</textarea></label>
    <button class="btn" type="submit">Save course</button>
    <button class="btn" type="submit" formmethod="post"
      formaction="{{ url_for('admin_course_delete', course_id=course.id) }}"
      onclick="return confirm('Delete this course and all of its data?')">Delete course</button>
  </form>{% else %}<p>No courses yet.</p>{% endfor %}
</section>
<section class="card"><h2>Sections and activities</h2>
  {% for section in sections %}<div class="admin-item">
    <strong>{{ section.course_title }} - {{ section.title }}</strong>
    <form method="post" action="{{ url_for('admin_section_delete', section_id=section.id) }}"
          style="display:inline">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <button class="btn" type="submit"
        onclick="return confirm('Delete this section and its activities?')">Delete section</button>
    </form>
  </div>{% endfor %}
  {% for activity in activities %}<div class="admin-item">
    <strong>{{ activity.course_title }} - {{ activity.section_title }} - {{ activity.title }}</strong>
    <form method="post" action="{{ url_for('admin_activity_delete', activity_id=activity.id) }}"
          style="display:inline">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <button class="btn" type="submit"
        onclick="return confirm('Delete this activity?')">Delete activity</button>
    </form>
  </div>{% endfor %}
</section>
<section class="card"><h2>Account roles</h2>
  {% for account in accounts %}<div class="admin-item">
    <h3>{{ account.name }} <small>{{ account.email }}</small></h3>
    <form class="admin-form" method="post"
          action="{{ url_for('admin_user_update', user_id=account.id) }}">
    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
    <label>Name<input name="name" value="{{ account.name }}" maxlength="120" required></label>
    <label>Email<input name="email" type="email" value="{{ account.email }}" maxlength="254" required></label>
    <button class="btn" type="submit">Save user details</button>
    </form>
    <form class="admin-form" method="post"
          action="{{ url_for('admin_user_role', user_id=account.id) }}">
    <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
    <label>Role<select name="role">
      <option value="student" {{ 'selected' if account.role == 'student' }}>Student</option>
      <option value="admin" {{ 'selected' if account.role == 'admin' }}>Admin</option>
    </select></label>
    <button class="btn" type="submit">Save role</button>
    <button class="btn" type="submit" formmethod="post"
      formaction="{{ url_for('admin_user_delete', user_id=account.id) }}"
      onclick="return confirm('Delete this account and its learning data?')">Delete account</button>
    </form>
    <h4>Course access and progress</h4>
    {% for course in user_course_data.get(account.id, []) %}<div>
      {{ course.title }} — {{ course.done }} of {{ course.total }} activities complete
      {% if course.seconds %}; {{ course.seconds|duration }}{% endif %}
      <form method="post"
            action="{{ url_for('admin_user_course', user_id=account.id, course_id=course.course_id) }}"
            style="display:inline">
        <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
        <input type="hidden" name="action" value="unenroll">
        <button class="btn" type="submit">Remove course access</button>
      </form>
    </div>{% endfor %}
    {% for course in courses %}{% if course.id not in enrolled_course_ids.get(account.id, []) %}
    <form method="post"
          action="{{ url_for('admin_user_course', user_id=account.id, course_id=course.id) }}"
          style="display:inline">
      <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
      <input type="hidden" name="action" value="enroll">
      <button class="btn" type="submit">Grant access to {{ course.title }}</button>
    </form>
    {% endif %}{% endfor %}
  </div>{% endfor %}
</section>
</main>{% endblock %}""",

"course.html": """{% extends "base.html" %}{% block title %}{{ course.title }}{% endblock %}
{% block body %}
<div class="layout">
  <aside class="drawer" aria-label="Course index">
    <h4>General</h4>
    <a href="#announcements" style="padding-left:30px">Announcements</a>
    {% for s in sections %}
      <h4>{{ s.title }}</h4>
      {% for a in s.activities %}
        <a href="#act-{{ a.id }}"><span class="tick {{ 'done' if a.done }}" data-side="{{ a.id }}"></span>{{ a.title }}</a>
      {% endfor %}
    {% endfor %}
  </aside>

  <main class="main">
    <h1>{{ course.title }}</h1>
    <div class="section" id="announcements">
      <h2>General</h2>
      <div class="announce">{{ course.announcement|safe }}</div>
    </div>
    {% for s in sections %}
    <div class="section"><h2>{{ s.title }}</h2><ul>
      {% for a in s.activities %}
      <li id="act-{{ a.id }}">
        <span class="tick {{ 'done' if a.done }}" data-id="{{ a.id }}" role="button"
              tabindex="0" title="Click to mark complete / incomplete"></span>
        <a href="{{ a.url }}">{{ a.title }}</a> <small style="color:#888">({{ a.kind }})</small>
      </li>{% endfor %}
    </ul></div>
    {% endfor %}
  </main>

  <aside class="side">
    <div class="card"><h3>Online users</h3>
      <div class="center" id="online-count">
        {{ online|length }} online user{{ '' if online|length == 1 else 's' }} (last 5 minutes)</div>
      <ul id="online-list" style="list-style:none;padding:0">
        {% for u in online %}<li style="margin:8px 0"><span class="avatar" style="width:34px;height:34px;font-size:12px">{{ u.name|initials }}</span>
          {{ u.name }}</li>{% endfor %}</ul></div>
    <div class="card"><h3>Course dedication</h3>
      <div class="center">Your estimated dedication time is<br><br>
        <span id="dedication">{{ dedication }}</span></div></div>
    <div class="card"><h3>Upcoming events</h3>
      {% if events %}<ul style="padding-left:18px">{% for e in events %}
        <li>{{ e.title }} &ndash; {{ e.starts_at|datefmt }}</li>{% endfor %}</ul>
      {% else %}<p>There are no upcoming events</p>{% endif %}
      <a href="#">Go to calendar...</a></div>
  </aside>
</div>

<script>
const COURSE = {{ course.id }};
function setTick(id, done){
  document.querySelectorAll('[data-id="'+id+'"],[data-side="'+id+'"]')
    .forEach(el => el.classList.toggle('done', done));
}
async function toggle(id){
  const r = await fetch('/api/course/'+COURSE+'/toggle/'+id, {method:'POST'});
  if(r.ok){ const j = await r.json(); setTick(id, j.done); }
}
document.querySelectorAll('.tick[data-id]').forEach(el => {
  el.addEventListener('click', () => toggle(el.dataset.id));
  el.addEventListener('keydown', e => { if(e.key==='Enter'||e.key===' '){e.preventDefault();toggle(el.dataset.id);} });
});
async function beat(){
  try{
    const r = await fetch('/api/heartbeat/'+COURSE, {method:'POST'});
    if(!r.ok) return;
    const j = await r.json();
    document.getElementById('dedication').textContent = j.dedication;
    document.getElementById('online-count').textContent =
      j.online.length + ' online user' + (j.online.length===1?'':'s') + ' (last 5 minutes)';
    const ul = document.getElementById('online-list'); ul.innerHTML='';
    j.online.forEach(n => { const li=document.createElement('li'); li.style.margin='8px 0';
      li.textContent=n; ul.appendChild(li); });
  }catch(e){}
}
setInterval(beat, 30000);
</script>
{% endblock %}""",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def format_duration(seconds):
    """3500 -> '58 mins', 10500 -> '2 hours 55 mins'."""
    seconds = max(0, int(seconds))
    hours, mins = divmod(seconds // 60, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    parts.append(f"{mins} min{'s' if mins != 1 else ''}")
    return " ".join(parts)


def initials(name):
    return "".join(w[0] for w in name.split()[:2]).upper() or "?"


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app_config()["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def current_app_config():
    from flask import current_app
    return current_app.config


def seed(db):
    """Create missing sample courses and enroll existing users without duplicating data."""
    if not db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        db.execute("INSERT INTO users(name,email,pw_hash) VALUES(?,?,?)",
                   ("Aditya Kadam", "demo@example.com", generate_password_hash("demo123")))

    seed_courses = [
        ("AI/ML for Geodata Analysis", ANNOUNCEMENT, SEED_SECTIONS),
        *ADDITIONAL_SEED_COURSES,
    ]
    for course_title, announcement, sections in seed_courses:
        course = db.execute("SELECT id FROM courses WHERE title=?", (course_title,)).fetchone()
        if course is None:
            cursor = db.execute("INSERT INTO courses(title,announcement) VALUES(?,?)",
                                (course_title, announcement))
            course_id = cursor.lastrowid
            for position, (section_title, activities) in enumerate(sections, 1):
                section_id = db.execute(
                    "INSERT INTO sections(course_id,title,position) VALUES(?,?,?)",
                    (course_id, section_title, position)).lastrowid
                for activity_position, (activity_title, kind) in enumerate(activities, 1):
                    db.execute(
                        "INSERT INTO activities(section_id,title,kind,position) VALUES(?,?,?,?)",
                        (section_id, activity_title, kind, activity_position))
        else:
            course_id = course["id"]
        db.execute(
            "INSERT OR IGNORE INTO enrollments(user_id,course_id) "
            "SELECT id, ? FROM users", (course_id,))
    db.commit()


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def csrf_token():
    if "_csrf_token" not in session:
        session["_csrf_token"] = secrets.token_urlsafe(32)
    return session["_csrf_token"]


def validate_csrf():
    token = request.form.get("csrf_token", "")
    expected = session.get("_csrf_token", "")
    if not expected or not secrets.compare_digest(token, expected):
        abort(400)


def safe_next(target):
    """Only allow same-site relative redirects (prevents open redirect)."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


# --------------------------------------------------------------------------- #
# App factory
# --------------------------------------------------------------------------- #
def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.path.join(os.path.dirname(os.path.abspath(__file__)), "eclass.db"),
        ADMIN_KEY=os.environ.get("ADMIN_KEY", "ECLASS-ADMIN-2026"),
    )
    if config:
        app.config.update(config)
    app.jinja_loader = DictLoader(TEMPLATES)
    app.jinja_env.filters["initials"] = initials
    app.jinja_env.filters["datefmt"] = lambda ts: time.strftime("%d %b %Y, %H:%M", time.localtime(ts))
    app.jinja_env.filters["duration"] = format_duration

    with app.app_context():
        db = sqlite3.connect(app.config["DATABASE"])
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        if "role" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'student'")
        db.commit()
        if not app.config.get("TESTING"):
            seed(db)
        db.execute(
            "INSERT OR IGNORE INTO course_starts(user_id,course_id,started_at) "
            "SELECT DISTINCT k.user_id,s.course_id,? FROM completions k "
            "JOIN activities a ON a.id=k.activity_id "
            "JOIN sections s ON s.id=a.section_id", (time.time(),))
        db.execute(
            "INSERT OR IGNORE INTO course_starts(user_id,course_id,started_at) "
            "SELECT user_id,course_id,? FROM time_spent WHERE seconds>0", (time.time(),))
        db.commit()
        db.close()

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            db = get_db()
            g.user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if g.user is None:
                session.clear()
            else:
                db.execute("UPDATE users SET last_seen=? WHERE id=?", (time.time(), uid))
                db.commit()

    @app.context_processor
    def inject_user():
        return {"user": g.get("user"), "csrf_token": csrf_token}

    @app.cli.command("promote-admin")
    @click.argument("email")
    def promote_admin(email):
        """Promote an existing account to administrator."""
        db = sqlite3.connect(app.config["DATABASE"])
        try:
            cursor = db.execute(
                "UPDATE users SET role='admin' WHERE email=?", (email.strip().lower(),))
            if cursor.rowcount == 0:
                raise click.ClickException(
                    "No account exists for that email. Register it first, then retry.")
            db.commit()
        finally:
            db.close()
        click.echo(f"Administrator role granted to {email.strip().lower()}.")

    # ----- auth ----- #
    @app.route("/")
    def index():
        return render_template("home.html")

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/info")
    def info():
        return render_template("info.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            row = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if row and check_password_hash(row["pw_hash"], request.form.get("password", "")):
                session.clear()
                session["uid"] = row["id"]
                default_endpoint = "admin" if row["role"] == "admin" else "dashboard"
                return redirect(safe_next(request.args.get("next")) or url_for(default_endpoint))
            flash("Invalid email or password.")
        return render_template("login.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            pw = request.form.get("password", "")
            admin_key = request.form.get("admin_key", "")
            configured_key = str(app.config.get("ADMIN_KEY", "") or "")
            role = "student"
            if admin_key:
                if not configured_key or not secrets.compare_digest(admin_key, configured_key):
                    flash("Invalid administrator key.")
                    return render_template("register.html"), 403
                role = "admin"
            if not name or "@" not in email or len(pw) < 6:
                flash("Enter a name, a valid email and a password of at least 6 characters.")
                return render_template("register.html"), 400
            db = get_db()
            try:
                cur = db.execute("INSERT INTO users(name,email,pw_hash,role) VALUES(?,?,?,?)",
                                 (name, email, generate_password_hash(pw), role))
            except sqlite3.IntegrityError:
                flash("That email is already registered.")
                return render_template("register.html"), 409
            # auto-enrol new users in every course (demo behaviour)
            db.execute("INSERT INTO enrollments SELECT ?, id FROM courses", (cur.lastrowid,))
            db.commit()
            session.clear()
            session["uid"] = cur.lastrowid
            return redirect(url_for("dashboard"))
        return render_template("register.html")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ----- course lists ----- #
    def user_courses(started_only=False):
        db = get_db()
        query = (
            "SELECT c.* FROM courses c JOIN enrollments e ON e.course_id=c.id "
            "WHERE e.user_id=?")
        if started_only:
            query += (
                " AND EXISTS (SELECT 1 FROM course_starts cs "
                "WHERE cs.user_id=e.user_id AND cs.course_id=c.id)"
                " AND NOT EXISTS (SELECT 1 FROM hidden_courses hc "
                "WHERE hc.user_id=e.user_id AND hc.course_id=c.id)")
        rows = db.execute(query + " ORDER BY c.title", (g.user["id"],)).fetchall()
        out = []
        for c in rows:
            total = db.execute(
                "SELECT COUNT(*) FROM activities a JOIN sections s ON s.id=a.section_id "
                "WHERE s.course_id=?", (c["id"],)).fetchone()[0]
            done = db.execute(
                "SELECT COUNT(*) FROM completions k JOIN activities a ON a.id=k.activity_id "
                "JOIN sections s ON s.id=a.section_id WHERE s.course_id=? AND k.user_id=?",
                (c["id"], g.user["id"])).fetchone()[0]
            out.append({"id": c["id"], "title": c["title"], "total": total, "done": done,
                        "percent": round(100 * done / total) if total else 0})
        return out

    @app.route("/dashboard")
    @login_required
    def dashboard():
        return render_template("courses.html", heading="Dashboard", courses=user_courses())

    @app.route("/my-courses")
    @login_required
    def my_courses():
        return render_template("courses.html", heading="My courses",
                               courses=user_courses(started_only=True))

    @app.route("/my-courses/<int:course_id>/remove", methods=["POST"])
    @login_required
    def remove_my_course(course_id):
        validate_csrf()
        db = get_db()
        started = db.execute(
            "SELECT 1 FROM course_starts WHERE user_id=? AND course_id=?",
            (g.user["id"], course_id)).fetchone()
        if started is None:
            abort(404)
        db.execute(
            "INSERT OR IGNORE INTO hidden_courses(user_id,course_id) VALUES(?,?)",
            (g.user["id"], course_id))
        db.commit()
        flash("Course removed from My courses. It remains available on your Dashboard.")
        return redirect(url_for("my_courses"))

    @app.route("/admin")
    @admin_required
    def admin():
        db = get_db()
        courses = db.execute("SELECT * FROM courses ORDER BY title").fetchall()
        sections = db.execute(
            "SELECT s.id, s.title, c.title AS course_title FROM sections s "
            "JOIN courses c ON c.id=s.course_id ORDER BY c.title, s.position").fetchall()
        activities = db.execute(
            "SELECT a.id, a.title, s.title AS section_title, c.title AS course_title "
            "FROM activities a JOIN sections s ON s.id=a.section_id "
            "JOIN courses c ON c.id=s.course_id ORDER BY c.title, s.position, a.position").fetchall()
        accounts = db.execute(
            "SELECT id, name, email, role FROM users ORDER BY name").fetchall()
        user_course_data = {}
        enrolled_course_ids = {}
        progress_rows = db.execute(
            "SELECT e.user_id, c.id AS course_id, c.title, "
            "COUNT(DISTINCT a.id) AS total, "
            "COUNT(DISTINCT k.activity_id) AS done, COALESCE(t.seconds, 0) AS seconds "
            "FROM enrollments e JOIN courses c ON c.id=e.course_id "
            "LEFT JOIN sections s ON s.course_id=c.id "
            "LEFT JOIN activities a ON a.section_id=s.id "
            "LEFT JOIN completions k ON k.activity_id=a.id AND k.user_id=e.user_id "
            "LEFT JOIN time_spent t ON t.user_id=e.user_id AND t.course_id=c.id "
            "GROUP BY e.user_id, c.id, c.title, t.seconds ORDER BY c.title").fetchall()
        for row in progress_rows:
            user_course_data.setdefault(row["user_id"], []).append(row)
            enrolled_course_ids.setdefault(row["user_id"], []).append(row["course_id"])
        stats = {
            "users": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "courses": len(courses),
            "sections": db.execute("SELECT COUNT(*) FROM sections").fetchone()[0],
            "activities": db.execute("SELECT COUNT(*) FROM activities").fetchone()[0],
        }
        return render_template("admin.html", courses=courses, sections=sections,
                               activities=activities, accounts=accounts, stats=stats,
                               user_course_data=user_course_data,
                               enrolled_course_ids=enrolled_course_ids)

    @app.route("/admin/courses", methods=["POST"])
    @admin_required
    def admin_courses():
        validate_csrf()
        title = request.form.get("title", "").strip()
        announcement = request.form.get("announcement", "").strip()
        if not title:
            abort(400, "A course title is required.")
        db = get_db()
        cursor = db.execute("INSERT INTO courses(title, announcement) VALUES(?, ?)",
                            (title, announcement))
        db.execute("INSERT INTO enrollments(user_id, course_id) SELECT id, ? FROM users",
                   (cursor.lastrowid,))
        db.commit()
        flash("Course created.")
        return redirect(url_for("admin"))

    @app.route("/admin/courses/<int:course_id>", methods=["POST"])
    @admin_required
    def admin_course_update(course_id):
        validate_csrf()
        title = request.form.get("title", "").strip()
        announcement = request.form.get("announcement", "").strip()
        if not title:
            abort(400, "A course title is required.")
        cursor = get_db().execute(
            "UPDATE courses SET title=?, announcement=? WHERE id=?",
            (title, announcement, course_id))
        if cursor.rowcount == 0:
            abort(404)
        get_db().commit()
        flash("Course updated.")
        return redirect(url_for("admin"))

    @app.route("/admin/sections", methods=["POST"])
    @admin_required
    def admin_sections():
        validate_csrf()
        title = request.form.get("title", "").strip()
        try:
            course_id = int(request.form.get("course_id", ""))
        except ValueError:
            abort(400, "Choose a valid course.")
        if not title:
            abort(400, "A section title is required.")
        db = get_db()
        if not db.execute("SELECT 1 FROM courses WHERE id=?", (course_id,)).fetchone():
            abort(404)
        position = db.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM sections WHERE course_id=?",
            (course_id,)).fetchone()[0]
        db.execute("INSERT INTO sections(course_id, title, position) VALUES(?, ?, ?)",
                   (course_id, title, position))
        db.commit()
        flash("Section added.")
        return redirect(url_for("admin"))

    @app.route("/admin/activities", methods=["POST"])
    @admin_required
    def admin_activities():
        validate_csrf()
        title = request.form.get("title", "").strip()
        kind = request.form.get("kind", "resource")
        url = request.form.get("url", "").strip() or "#"
        if not title:
            abort(400, "An activity title is required.")
        if kind not in {"resource", "file", "video", "quiz", "assignment"}:
            abort(400, "Choose a valid activity type.")
        if not (url == "#" or (url.startswith("/") and not url.startswith("//"))
                or url.lower().startswith(("http://", "https://"))):
            abort(400, "Activity links must be HTTP(S) or local paths.")
        try:
            section_id = int(request.form.get("section_id", ""))
        except ValueError:
            abort(400, "Choose a valid section.")
        db = get_db()
        if not db.execute("SELECT 1 FROM sections WHERE id=?", (section_id,)).fetchone():
            abort(404)
        position = db.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM activities WHERE section_id=?",
            (section_id,)).fetchone()[0]
        db.execute(
            "INSERT INTO activities(section_id, title, kind, url, position) VALUES(?, ?, ?, ?, ?)",
            (section_id, title, kind, url, position))
        db.commit()
        flash("Activity added.")
        return redirect(url_for("admin"))

    @app.route("/admin/users/<int:user_id>/role", methods=["POST"])
    @admin_required
    def admin_user_role(user_id):
        validate_csrf()
        role = request.form.get("role", "")
        if role not in {"student", "admin"}:
            abort(400, "Choose a valid account role.")
        db = get_db()
        account = db.execute("SELECT id, role FROM users WHERE id=?", (user_id,)).fetchone()
        if account is None:
            abort(404)
        if account["role"] == "admin" and role == "student":
            admin_count = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if admin_count <= 1:
                abort(409, "At least one administrator must remain.")
        db.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
        db.commit()
        flash("Account role updated.")
        return redirect(url_for("admin"))

    @app.route("/admin/users/<int:user_id>/edit", methods=["POST"])
    @admin_required
    def admin_user_update(user_id):
        validate_csrf()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        if not name or len(name) > 120 or "@" not in email or len(email) > 254:
            abort(400, "Enter a valid name and email address.")
        db = get_db()
        try:
            cursor = db.execute(
                "UPDATE users SET name=?, email=? WHERE id=?", (name, email, user_id))
        except sqlite3.IntegrityError:
            abort(409, "That email address is already in use.")
        if cursor.rowcount == 0:
            abort(404)
        db.commit()
        flash("User details updated.")
        return redirect(url_for("admin"))

    @app.route("/admin/users/<int:user_id>/courses/<int:course_id>", methods=["POST"])
    @admin_required
    def admin_user_course(user_id, course_id):
        validate_csrf()
        action = request.form.get("action", "")
        if action not in {"enroll", "unenroll"}:
            abort(400, "Choose a valid course access action.")
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone() is None:
            abort(404)
        if db.execute("SELECT 1 FROM courses WHERE id=?", (course_id,)).fetchone() is None:
            abort(404)
        if action == "enroll":
            db.execute(
                "INSERT OR IGNORE INTO enrollments(user_id, course_id) VALUES(?, ?)",
                (user_id, course_id))
            flash("Course access granted.")
        else:
            db.execute(
                "DELETE FROM enrollments WHERE user_id=? AND course_id=?",
                (user_id, course_id))
            flash("Course access removed. Existing learning progress was preserved.")
        db.commit()
        return redirect(url_for("admin"))

    @app.route("/admin/courses/<int:course_id>/delete", methods=["POST"])
    @admin_required
    def admin_course_delete(course_id):
        validate_csrf()
        db = get_db()
        if db.execute("SELECT 1 FROM courses WHERE id=?", (course_id,)).fetchone() is None:
            abort(404)
        db.execute(
            "DELETE FROM completions WHERE activity_id IN "
            "(SELECT a.id FROM activities a JOIN sections s ON s.id=a.section_id "
            "WHERE s.course_id=?)", (course_id,))
        db.execute(
            "DELETE FROM activities WHERE section_id IN "
            "(SELECT id FROM sections WHERE course_id=?)", (course_id,))
        db.execute("DELETE FROM sections WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM course_starts WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM hidden_courses WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM time_spent WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM events WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM enrollments WHERE course_id=?", (course_id,))
        db.execute("DELETE FROM courses WHERE id=?", (course_id,))
        db.commit()
        flash("Course deleted.")
        return redirect(url_for("admin"))

    @app.route("/admin/sections/<int:section_id>/delete", methods=["POST"])
    @admin_required
    def admin_section_delete(section_id):
        validate_csrf()
        db = get_db()
        if db.execute("SELECT 1 FROM sections WHERE id=?", (section_id,)).fetchone() is None:
            abort(404)
        db.execute(
            "DELETE FROM completions WHERE activity_id IN "
            "(SELECT id FROM activities WHERE section_id=?)", (section_id,))
        db.execute("DELETE FROM activities WHERE section_id=?", (section_id,))
        db.execute("DELETE FROM sections WHERE id=?", (section_id,))
        db.commit()
        flash("Section deleted.")
        return redirect(url_for("admin"))

    @app.route("/admin/activities/<int:activity_id>/delete", methods=["POST"])
    @admin_required
    def admin_activity_delete(activity_id):
        validate_csrf()
        db = get_db()
        if db.execute("SELECT 1 FROM activities WHERE id=?", (activity_id,)).fetchone() is None:
            abort(404)
        db.execute("DELETE FROM completions WHERE activity_id=?", (activity_id,))
        db.execute("DELETE FROM activities WHERE id=?", (activity_id,))
        db.commit()
        flash("Activity deleted.")
        return redirect(url_for("admin"))

    @app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
    @admin_required
    def admin_user_delete(user_id):
        validate_csrf()
        db = get_db()
        account = db.execute("SELECT id, role FROM users WHERE id=?", (user_id,)).fetchone()
        if account is None:
            abort(404)
        if user_id == g.user["id"]:
            abort(409, "You cannot delete your own administrator account.")
        if account["role"] == "admin":
            admin_count = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if admin_count <= 1:
                abort(409, "At least one administrator must remain.")
        db.execute("DELETE FROM completions WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM course_starts WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM hidden_courses WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM time_spent WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM enrollments WHERE user_id=?", (user_id,))
        db.execute("DELETE FROM users WHERE id=?", (user_id,))
        db.commit()
        flash("Account deleted.")
        return redirect(url_for("admin"))

    # ----- course page ----- #
    def require_enrolment(course_id):
        db = get_db()
        course = db.execute("SELECT * FROM courses WHERE id=?", (course_id,)).fetchone()
        if course is None:
            abort(404)
        ok = db.execute("SELECT 1 FROM enrollments WHERE user_id=? AND course_id=?",
                        (g.user["id"], course_id)).fetchone()
        if not ok:
            abort(403)
        db.execute(
            "INSERT OR IGNORE INTO course_starts(user_id,course_id,started_at) VALUES(?,?,?)",
            (g.user["id"], course_id, time.time()))
        db.execute(
            "DELETE FROM hidden_courses WHERE user_id=? AND course_id=?",
            (g.user["id"], course_id))
        db.commit()
        return course

    def online_users(course_id):
        cutoff = time.time() - ONLINE_WINDOW
        return get_db().execute(
            "SELECT u.id, u.name FROM users u JOIN enrollments e ON e.user_id=u.id "
            "WHERE e.course_id=? AND u.last_seen >= ? ORDER BY u.name",
            (course_id, cutoff)).fetchall()

    def dedication_seconds(course_id):
        row = get_db().execute("SELECT seconds FROM time_spent WHERE user_id=? AND course_id=?",
                               (g.user["id"], course_id)).fetchone()
        return row["seconds"] if row else 0

    @app.route("/course/<int:course_id>")
    @login_required
    def course(course_id):
        c = require_enrolment(course_id)
        db = get_db()
        done_ids = {r[0] for r in db.execute(
            "SELECT activity_id FROM completions WHERE user_id=?", (g.user["id"],))}
        sections = []
        for s in db.execute("SELECT * FROM sections WHERE course_id=? ORDER BY position",
                            (course_id,)):
            acts = [dict(a, done=a["id"] in done_ids) for a in db.execute(
                "SELECT * FROM activities WHERE section_id=? ORDER BY position", (s["id"],))]
            sections.append({"title": s["title"], "activities": acts})
        events = db.execute("SELECT * FROM events WHERE course_id=? AND starts_at>=? "
                            "ORDER BY starts_at", (course_id, time.time())).fetchall()
        return render_template("course.html", course=c, sections=sections, events=events,
                               online=online_users(course_id),
                               dedication=format_duration(dedication_seconds(course_id)))

    # ----- JSON API ----- #
    @app.route("/api/course/<int:course_id>/toggle/<int:activity_id>", methods=["POST"])
    @login_required
    def toggle_completion(course_id, activity_id):
        require_enrolment(course_id)
        db = get_db()
        belongs = db.execute(
            "SELECT 1 FROM activities a JOIN sections s ON s.id=a.section_id "
            "WHERE a.id=? AND s.course_id=?", (activity_id, course_id)).fetchone()
        if not belongs:
            abort(404)
        uid = g.user["id"]
        if db.execute("SELECT 1 FROM completions WHERE user_id=? AND activity_id=?",
                      (uid, activity_id)).fetchone():
            db.execute("DELETE FROM completions WHERE user_id=? AND activity_id=?",
                       (uid, activity_id))
            done = False
        else:
            db.execute("INSERT INTO completions VALUES(?,?)", (uid, activity_id))
            done = True
        db.commit()
        return jsonify(done=done)

    @app.route("/api/heartbeat/<int:course_id>", methods=["POST"])
    @login_required
    def heartbeat(course_id):
        require_enrolment(course_id)
        db = get_db()
        now = time.time()
        last = g.user["last_beat"]
        gap = min(now - last, MAX_BEAT_GAP) if last else 0
        if gap > 0:
            db.execute(
                "INSERT INTO time_spent(user_id,course_id,seconds) VALUES(?,?,?) "
                "ON CONFLICT(user_id,course_id) DO UPDATE SET seconds=seconds+excluded.seconds",
                (g.user["id"], course_id, int(gap)))
        db.execute("UPDATE users SET last_beat=? WHERE id=?", (now, g.user["id"]))
        db.commit()
        return jsonify(dedication=format_duration(dedication_seconds(course_id)),
                       online=[u["name"] for u in online_users(course_id)])

    return app


if __name__ == "__main__":
    create_app().run(debug=True)
