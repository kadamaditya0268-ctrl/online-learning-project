import sqlite3
import time

import pytest
from werkzeug.security import generate_password_hash

from app import create_app, format_duration, initials


@pytest.fixture
def env(tmp_path):
    path = str(tmp_path / "t.db")
    app = create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "x"})
    db = sqlite3.connect(path)
    pw = generate_password_hash("secret1")
    db.execute("INSERT INTO users(name,email,pw_hash) VALUES('Aditya Kadam','a@x.com',?)", (pw,))
    db.execute("INSERT INTO users(name,email,pw_hash) VALUES('Other User','o@x.com',?)", (pw,))
    db.execute("INSERT INTO courses(title,announcement) VALUES('Course One','<p>Hello all</p>')")
    db.execute("INSERT INTO courses(title) VALUES('Course Two')")
    db.execute("INSERT INTO sections(course_id,title,position) VALUES(1,'Live Lecture',1)")
    db.execute("INSERT INTO sections(course_id,title,position) VALUES(2,'Other',1)")
    db.execute("INSERT INTO activities(section_id,title,kind,position) VALUES(1,'Lecture 1','video',1)")
    db.execute("INSERT INTO activities(section_id,title,kind,position) VALUES(1,'Lecture 2','video',2)")
    db.execute("INSERT INTO activities(section_id,title,kind,position) VALUES(2,'Hidden','file',1)")
    db.execute("INSERT INTO enrollments VALUES(1,1)")   # Aditya -> course 1 only
    db.execute("INSERT INTO enrollments VALUES(2,1)")
    db.commit()
    yield app, db
    db.close()


def login(client, email="a@x.com", pw="secret1"):
    return client.post("/login", data={"email": email, "password": pw})


def test_helpers():
    assert format_duration(0) == "0 mins"
    assert format_duration(60) == "1 min"
    assert format_duration(2 * 3600 + 55 * 60) == "2 hours 55 mins"
    assert format_duration(3600) == "1 hour 0 mins"
    assert initials("Aditya Kadam") == "AK"


def test_redirects_when_logged_out(env):
    c = env[0].test_client()
    assert c.get("/dashboard").status_code == 302
    assert c.get("/course/1").status_code == 302
    assert c.post("/api/heartbeat/1").status_code == 302


def test_home_shows_online_learning_landing_page(env):
    response = env[0].test_client().get("/")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Online<br>education</h1>" in html
    assert "Welcome to online learning program" in html
    assert "Get started" in html
    assert 'aria-label="A learner studying with a digital course"' in html
    assert ".landing-page" in html and "radial-gradient" in html
    assert 'href="/about">About us</a>' in html
    assert 'href="/info">Info</a>' in html
    assert "Portfolio" not in html and 'href="#portfolio"' not in html
    assert "About E-Class" not in html
    assert 'href="#contact"' in html
    assert 'id="contact"' in html
    assert "Onlinelearning 123" in html
    assert "Pune" in html
    assert "Instagram" in html and "Facebook" in html


def test_info_page_shows_only_signed_in_users_account_details(env):
    app, _db = env
    client = app.test_client()

    guest_html = client.get("/info").get_data(as_text=True)
    assert "Sign in to view your account information." in guest_html
    assert "a@x.com" not in guest_html

    login(client)
    html = client.get("/info").get_data(as_text=True)
    assert "Aditya Kadam" in html
    assert "a@x.com" in html
    assert "Student" in html
    assert "secret1" not in html


def test_info_page_does_not_show_admin_details(env):
    app, _db = env
    app.test_cli_runner().invoke(args=["promote-admin", "a@x.com"])
    client = app.test_client()
    login(client)

    html = client.get("/info").get_data(as_text=True)
    assert "Administrator account information is available in the admin panel." in html
    assert "Open admin panel" in html
    assert "<dd>Aditya Kadam</dd>" not in html
    assert "a@x.com" not in html


def test_info_link_is_available_across_site_pages(env):
    app, _db = env
    client = app.test_client()
    for path in ("/", "/about", "/login", "/register"):
        assert 'href="/info">Info</a>' in client.get(path).get_data(as_text=True)

    login(client)
    for path in ("/dashboard", "/my-courses", "/course/1", "/info"):
        assert 'href="/info">Info</a>' in client.get(path).get_data(as_text=True)


def test_about_page_contains_platform_information(env):
    response = env[0].test_client().get("/about")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "About E-Class" in html
    assert "online learning platform" in html
    assert "href=\"/\">Home</a>" in html


def test_login_ok_and_bad(env):
    c = env[0].test_client()
    assert login(c, pw="wrong").status_code == 200
    r = login(c)
    assert r.status_code == 302 and r.headers["Location"].endswith("/dashboard")


def test_open_redirect_blocked(env):
    c = env[0].test_client()
    r = c.post("/login?next=//evil.com", data={"email": "a@x.com", "password": "secret1"})
    assert r.headers["Location"].endswith("/dashboard")


def test_register(env):
    c = env[0].test_client()
    r = c.post("/register", data={"name": "New Person", "email": "n@x.com",
                                  "password": "abcdef", "role": "admin"})
    assert r.status_code == 302
    assert c.get("/dashboard").status_code == 200
    assert env[1].execute("SELECT role FROM users WHERE email='n@x.com'").fetchone()[0] == "student"
    # duplicate + weak password
    assert env[0].test_client().post(
        "/register", data={"name": "N", "email": "n@x.com", "password": "abcdef"}).status_code == 409
    assert env[0].test_client().post(
        "/register", data={"name": "N", "email": "z@x.com", "password": "123"}).status_code == 400


def test_admin_registration_requires_the_unique_key(tmp_path):
    path = str(tmp_path / "admin-key.db")
    app = create_app({
        "TESTING": True,
        "DATABASE": path,
        "SECRET_KEY": "x",
        "ADMIN_KEY": "unique-admin-key",
    })
    c = app.test_client()

    response = c.post("/register", data={
        "name": "Invalid Admin",
        "email": "bad-admin@example.com",
        "password": "secret1",
        "admin_key": "wrong-key",
    })
    assert response.status_code == 403

    response = c.post("/register", data={
        "name": "Valid Admin",
        "email": "valid-admin@example.com",
        "password": "secret1",
        "admin_key": "unique-admin-key",
    })
    assert response.status_code == 302
    assert c.get("/admin").status_code == 200


def test_students_cannot_access_admin_changes(env):
    assert env[0].test_client().get("/admin").status_code == 302
    c = env[0].test_client()
    login(c)
    assert c.get("/admin").status_code == 403
    assert c.post("/admin/courses", data={"title": "Unauthorized"}).status_code == 403
    assert c.post("/admin/users/2/edit", data={"name": "Changed", "email": "changed@example.com"}).status_code == 403
    assert env[1].execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 2


def test_admin_can_view_and_edit_user_details_and_course_access(env):
    app, db = env
    app.test_cli_runner().invoke(args=["promote-admin", "a@x.com"])
    client = app.test_client()
    login(client)
    html = client.get("/admin").get_data(as_text=True)
    assert "Course One" in html
    assert "0 of 2 activities complete" in html
    with client.session_transaction() as session:
        token = session["_csrf_token"]

    response = client.post("/admin/users/2/edit", data={
        "csrf_token": token,
        "name": "Updated User",
        "email": "updated@example.com",
    })
    assert response.status_code == 302
    assert db.execute("SELECT name, email FROM users WHERE id=2").fetchone() == (
        "Updated User", "updated@example.com")

    response = client.post("/admin/users/2/courses/2", data={
        "csrf_token": token, "action": "enroll",
    })
    assert response.status_code == 302
    assert db.execute(
        "SELECT COUNT(*) FROM enrollments WHERE user_id=2 AND course_id=2").fetchone()[0] == 1
    response = client.post("/admin/users/2/courses/1", data={
        "csrf_token": token, "action": "unenroll",
    })
    assert response.status_code == 302
    assert db.execute(
        "SELECT COUNT(*) FROM enrollments WHERE user_id=2 AND course_id=1").fetchone()[0] == 0


def test_admin_cli_and_management_routes(env):
    app, db = env
    result = app.test_cli_runner().invoke(args=["promote-admin", "a@x.com"])
    assert result.exit_code == 0, result.output

    c = app.test_client()
    assert login(c).headers["Location"].endswith("/admin")
    response = c.get("/admin")
    assert response.status_code == 200
    assert "Account roles" in response.get_data(as_text=True)
    with c.session_transaction() as session:
        token = session["_csrf_token"]

    assert c.post("/admin/courses", data={"title": "Invalid CSRF"}).status_code == 400
    response = c.post("/admin/courses", data={
        "csrf_token": token,
        "title": "New course",
        "announcement": "Welcome",
    })
    assert response.status_code == 302
    course_id = db.execute("SELECT id FROM courses WHERE title='New course'").fetchone()[0]
    assert db.execute("SELECT COUNT(*) FROM enrollments WHERE course_id=?", (course_id,)).fetchone()[0] == 2

    response = c.post("/admin/sections", data={
        "csrf_token": token, "course_id": str(course_id), "title": "Getting started",
    })
    assert response.status_code == 302
    section_id = db.execute(
        "SELECT id FROM sections WHERE course_id=? AND title='Getting started'",
        (course_id,)).fetchone()[0]
    response = c.post("/admin/activities", data={
        "csrf_token": token, "section_id": str(section_id), "title": "Lesson one",
        "kind": "video", "url": "javascript:alert(1)",
    })
    assert response.status_code == 400
    response = c.post("/admin/activities", data={
        "csrf_token": token, "section_id": str(section_id), "title": "Lesson one",
        "kind": "video", "url": "https://example.com/lesson",
    })
    assert response.status_code == 302
    assert db.execute(
        "SELECT COUNT(*) FROM activities WHERE section_id=? AND title='Lesson one'",
        (section_id,)).fetchone()[0] == 1

    response = c.post("/admin/users/2/role", data={"csrf_token": token, "role": "admin"})
    assert response.status_code == 302
    assert db.execute("SELECT role FROM users WHERE id=2").fetchone()[0] == "admin"
    response = c.post("/admin/users/2/role", data={"csrf_token": token, "role": "student"})
    assert response.status_code == 302
    assert c.post("/admin/users/1/role", data={
        "csrf_token": token, "role": "student",
    }).status_code == 409


def test_existing_database_gets_student_role_migration(tmp_path):
    path = str(tmp_path / "legacy.db")
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, "
        "pw_hash TEXT NOT NULL, last_seen REAL, last_beat REAL)")
    db.execute("INSERT INTO users(name,email,pw_hash) VALUES('Legacy User','legacy@example.com','hash')")
    db.commit()
    db.close()

    create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "x"})
    db = sqlite3.connect(path)
    assert db.execute("SELECT role FROM users WHERE email='legacy@example.com'").fetchone()[0] == "student"
    db.close()


def test_dashboard_lists_only_enrolled(env):
    c = env[0].test_client(); login(c)
    html = c.get("/dashboard").get_data(as_text=True)
    assert "Course One" in html and "Course Two" not in html
    assert '<body class="catalog-page">' in html
    assert "body.catalog-page{background:#4a3568}" in html


def test_my_courses_lists_only_courses_the_user_started(env):
    app, db = env
    db.execute("INSERT INTO enrollments VALUES(1,2)")
    db.commit()
    c = app.test_client()
    login(c)

    assert "Course One" in c.get("/dashboard").get_data(as_text=True)
    html = c.get("/my-courses").get_data(as_text=True)
    assert "No courses started yet." in html
    assert "Course One" not in html and "Course Two" not in html
    assert '<body class="catalog-page">' in html

    assert c.get("/course/1").status_code == 200
    html = c.get("/my-courses").get_data(as_text=True)
    assert "Course One" in html and "Course Two" not in html

    assert c.get("/course/2").status_code == 200
    html = c.get("/my-courses").get_data(as_text=True)
    assert "Course One" in html and "Course Two" in html


def test_user_can_remove_own_course_from_my_courses(env):
    app, db = env
    client = app.test_client()
    login(client)
    assert client.get("/course/1").status_code == 200
    my_courses = client.get("/my-courses").get_data(as_text=True)
    assert "Remove from My courses" in my_courses
    with client.session_transaction() as session:
        token = session["_csrf_token"]

    assert client.post("/my-courses/1/remove").status_code == 400
    response = client.post("/my-courses/1/remove", data={"csrf_token": token})
    assert response.status_code == 302
    assert "Course One" not in client.get("/my-courses").get_data(as_text=True)
    assert "Course One" in client.get("/dashboard").get_data(as_text=True)
    assert db.execute(
        "SELECT COUNT(*) FROM courses WHERE id=1").fetchone()[0] == 1

    other_user = app.test_client()
    login(other_user, "o@x.com")
    assert other_user.get("/course/1").status_code == 200
    assert "Course One" in other_user.get("/my-courses").get_data(as_text=True)

    assert client.get("/course/1").status_code == 200
    assert "Course One" in client.get("/my-courses").get_data(as_text=True)


def test_existing_progress_marks_course_as_started(tmp_path):
    path = str(tmp_path / "progress.db")
    app = create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "x"})
    db = sqlite3.connect(path)
    pw = generate_password_hash("secret1")
    db.execute("INSERT INTO users(name,email,pw_hash) VALUES('Learner','learner@example.com',?)", (pw,))
    db.execute("INSERT INTO courses(title) VALUES('Started course')")
    db.execute("INSERT INTO enrollments VALUES(1,1)")
    db.execute("INSERT INTO sections(course_id,title,position) VALUES(1,'Section',1)")
    db.execute("INSERT INTO activities(section_id,title,position) VALUES(1,'Activity',1)")
    db.execute("INSERT INTO completions VALUES(1,1)")
    db.commit()
    db.close()

    app = create_app({"TESTING": True, "DATABASE": path, "SECRET_KEY": "x"})
    c = app.test_client()
    login(c, "learner@example.com")
    assert "Started course" in c.get("/my-courses").get_data(as_text=True)


def test_course_page_renders_panels(env):
    c = env[0].test_client(); login(c)
    html = c.get("/course/1").get_data(as_text=True)
    for text in ("Course One", "Hello all", "Lecture 1", "Online users",
                 "Course dedication", "Upcoming events", "There are no upcoming events"):
        assert text in html


def test_course_access_control(env):
    c = env[0].test_client(); login(c)
    assert c.get("/course/2").status_code == 403
    assert c.get("/course/999").status_code == 404


def test_toggle_completion(env):
    app, db = env
    c = app.test_client(); login(c)
    assert c.post("/api/course/1/toggle/1").get_json() == {"done": True}
    assert db.execute("SELECT COUNT(*) FROM completions").fetchone()[0] == 1
    assert "50%" in c.get("/dashboard").get_data(as_text=True)
    assert c.post("/api/course/1/toggle/1").get_json() == {"done": False}
    assert db.execute("SELECT COUNT(*) FROM completions").fetchone()[0] == 0


def test_toggle_rejects_foreign_activity(env):
    c = env[0].test_client(); login(c)
    assert c.post("/api/course/1/toggle/3").status_code == 404   # belongs to course 2
    assert c.post("/api/course/2/toggle/3").status_code == 403   # not enrolled


def test_online_users_window(env):
    app, db = env
    c = app.test_client(); login(c)                 # Aditya just became active
    db.execute("UPDATE users SET last_seen=? WHERE id=2", (time.time() - 3600,))
    db.commit()
    data = c.post("/api/heartbeat/1").get_json()
    assert data["online"] == ["Aditya Kadam"]
    db.execute("UPDATE users SET last_seen=? WHERE id=2", (time.time() - 60,))
    db.commit()
    assert set(c.post("/api/heartbeat/1").get_json()["online"]) == {"Aditya Kadam", "Other User"}


def test_dedication_time_accumulates_and_is_capped(env):
    app, db = env
    c = app.test_client(); login(c)
    assert c.post("/api/heartbeat/1").get_json()["dedication"] == "0 mins"  # first beat: 0
    db.execute("UPDATE users SET last_beat=? WHERE id=1", (time.time() - 30,)); db.commit()
    c.post("/api/heartbeat/1")
    secs = db.execute("SELECT seconds FROM time_spent WHERE user_id=1").fetchone()[0]
    assert 29 <= secs <= 31
    db.execute("UPDATE users SET last_beat=? WHERE id=1", (time.time() - 99999,)); db.commit()
    c.post("/api/heartbeat/1")
    secs2 = db.execute("SELECT seconds FROM time_spent WHERE user_id=1").fetchone()[0]
    assert secs2 - secs == 60                        # capped, can't inflate hours


def test_upcoming_events_shown(env):
    app, db = env
    db.execute("INSERT INTO events(course_id,title,starts_at) VALUES(1,'Live Q&A',?)",
               (time.time() + 86400,))
    db.execute("INSERT INTO events(course_id,title,starts_at) VALUES(1,'Past event',?)",
               (time.time() - 86400,))
    db.commit()
    c = app.test_client(); login(c)
    html = c.get("/course/1").get_data(as_text=True)
    assert "Live Q&amp;A" in html and "Past event" not in html


def test_logout_requires_post(env):
    c = env[0].test_client(); login(c)
    assert c.get("/logout").status_code == 405
    assert c.post("/logout").status_code == 302
    assert c.get("/dashboard").status_code == 302


def test_seeded_app_boots(tmp_path):
    """Default courses are seeded once and available to the demo learner."""
    database = str(tmp_path / "s.db")
    app = create_app({"DATABASE": database, "SECRET_KEY": "x"})
    c = app.test_client()
    assert login(c, "demo@example.com", "demo123").status_code == 302
    html = c.get("/course/1").get_data(as_text=True)
    assert "AI/ML for Geodata Analysis" in html and "Machine Learning for geospa" in html
    my_courses = c.get("/my-courses").get_data(as_text=True)
    assert "AI/ML for Geodata Analysis" in my_courses
    for title in ("Artificial Intelligence (AI)", "AWS Cloud Computing",
                  "Python Programming", "Java Programming"):
        assert title not in my_courses

    db = sqlite3.connect(database)
    course_ids = [row[0] for row in db.execute(
        "SELECT id FROM courses WHERE title!='AI/ML for Geodata Analysis'")]
    db.close()
    for course_id in course_ids:
        assert c.get(f"/course/{course_id}").status_code == 200

    my_courses = c.get("/my-courses").get_data(as_text=True)
    for title in ("Artificial Intelligence (AI)", "AWS Cloud Computing",
                  "Python Programming", "Java Programming"):
        assert title in my_courses

    create_app({"DATABASE": database, "SECRET_KEY": "x"})
    db = sqlite3.connect(database)
    assert db.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 5
    assert db.execute("SELECT COUNT(*) FROM enrollments").fetchone()[0] == 5
    db.close()
