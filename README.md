# Skills Marketplace

CS162 final project. A Flask app where people post what they want to learn or teach.

## Run locally

Use Python 3.12. On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m flask --app app seed-demo
python run.py
```

On Windows (PowerShell), you can run the virtual environment's Python directly:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app seed-demo
.\.venv\Scripts\python.exe run.py
```

Then open http://127.0.0.1:5001. You can sign up with your own account, or sign in with
one of the demo accounts below.

`seed-demo` loads the skill catalog and the demo accounts. To start with an empty app
instead, skip it: `python run.py` loads the skill catalog and security questions by itself
on start, so sign-up works on a fresh database. Running `seed-demo` again changes nothing,
and if a demo username or email is already taken by a real account, that demo person is
skipped and the real account is left as it is.

### Demo accounts

Every password is `demo1234` (security answer: `demo`). They are made-up people from
different countries and timezones, with bios, skills, chats and lessons, so every page has
something to show.

| Username | Teaches | Wants to learn | Shows |
|---|---|---|---|
| demo | Python, Statistics, Excel | Spanish, Guitar, Graphic Design | Every lesson state: a request to answer, one waiting on carmen, an accepted lesson, past lessons to confirm, a completed one and a cancelled one. Two-way matches with carmen, mateo, alex, maria fernanda gonzalez |
| broke | Chess, Trivia, Board Games | Python, Piano, Cooking | 0 available points (all 3 reserved), so it can't ask to learn |
| alex | Guitar, Music Theory, Chess | Spanish, Cooking, Statistics | An empty profile (no country, timezone or bio) |
| fatima | Baking, French, Arabic | Digital Marketing, Photography, Python | A long bio ("Read more") |
| maria fernanda gonzalez | Spanish, Salsa, Mexican Cuisine | English, Python, Photography | A long username |
| mateo, carmen, linh, jiwoo, amara, hiroshi, priya, lucas, sofia, omar, chloe, noah | 3 to 4 each | 3 each | Ordinary people with chats and some finished lessons |

If you sign up yourself, these skills have the most people to match with:
to learn, Spanish, Excel, Python, Guitar, Statistics, Cooking, French; to share, Python,
Spanish, Guitar, English, Photography, Cooking. To try both sides of a lesson (ask and
accept), log in as the other person: every username you see in the app is a demo account
with the password `demo1234` (the login page says so too). Or sign up a second account in a
private window.

Lesson times are set when the demo data is loaded. To reset everything, stop the app,
delete `instance/skills.db` and run `seed-demo` again.

### Load the skill catalog

`python run.py` loads the catalog on start. You can also load it yourself with
`python -m flask --app app seed`. It loads the fixed categories and skills used by
onboarding, profiles and dashboard filters.
Running it again adds any missing catalog entries and keeps existing accounts
and saved choices.

For an old development database created before skill categories were added,
stop the app and move the SQLite file (by default `instance/skills.db`) to a
backup location. Run the seed command to create a fresh test database.
For databases that already have skill categories, follow the upgrade steps below.

### Upgrade an existing database

Before starting an updated installation that already has a database, stop the
server and run this from the project root after installing the requirements:

```bash
.venv/bin/python -m flask --app run upgrade-db
```

On Windows, use `.\.venv\Scripts\python.exe -m flask --app run upgrade-db`.
The command adds missing profile, points and password-recovery columns while
preserving accounts and profile data. Existing accounts start with 3 points and no
reservations, and running the command again preserves their balances. It also creates
and seeds the five security questions. `db.create_all()` does not upgrade existing
tables, so run the command before serving an existing database.

### Chat, lessons and points

**Chat.** Open another person's chat from the dashboard (**Connect**). Messages are saved
in the database (sender, receiver, text, time), survive a server restart, and only the two
people in a chat can see them. **Messages** lists your conversations, newest first. The chat
page shows the latest 200 messages of a conversation.

**Requesting a lesson.** Everyone starts with 3 points. In a chat, select **Request a lesson**.
Either person can send the request: choose a skill the other person teaches (you learn) or a
skill you teach (you teach), and a future time in Coordinated Universal Time (UTC). Agree on the
time in the chat first. Sending a request does not reserve anything. The **Lessons** page shows
your balance and every lesson you are in, whatever its status: *requested*, *scheduled*,
*completed* or *cancelled*.

**Answering.** The other person sees a box pinned at the top of the chat (it appears when the
chat page is loaded; there is no live update) with **Accept** and **Decline**. Accepting makes the
lesson *scheduled* and reserves one point of the learner, who always pays whoever sent the
request. If the learner has no available point, the request cannot be accepted. The sender can
withdraw a request that has not been answered.

**Confirming.** After the scheduled time a second pinned box asks whether the lesson happened.
When both people confirm, one point moves from the learner to the teacher, once per lesson.
Either person can cancel an accepted lesson until someone has confirmed, which releases the
reservation. After one confirmation the lesson can no longer be cancelled, and the point stays
reserved until the other person confirms too. There is no time-out yet.

**If you ran the points branch (#50) before:** the `lessons` table changed (new `requested`
status, `requested_by_id` and `accepted_at` columns). `db.create_all()` and `upgrade-db` do
not change existing tables, so delete the local database file (`instance/skills.db`) and
create it again with `python -m flask --app run seed`. The new `messages` table is created
automatically.

### Command shortcuts

The Makefile supports macOS, Linux, and Windows with GNU Make installed. On macOS,
`make` is available through the Xcode Command Line Tools; Windows needs a separate
GNU Make installation available as `make` in your terminal. If `make` is unavailable,
use the manual commands above.

Run these from the project root. They use `.venv` directly, so activation isn't needed.
The Makefile selects `.venv/bin/python` on macOS/Linux and
`.venv/Scripts/python.exe` on Windows.

```bash
make setup  # create the virtual environment and install dependencies
make seed   # load the fixed skill categories and skills
make seed-demo  # load the catalog plus the demo accounts, chats and lessons
make dev    # start the app on port 5001 with hot reload
make test   # run tests
```

Running `make` without a target also starts the app.

## Run tests

```bash
pytest
```

Or run `make test` from the project root. On Windows without Make, use
`.\.venv\Scripts\python.exe -m pytest`.

### Writing tests

Create a file named `test_*.py` inside `tests/`, and name each test function
`test_*` so pytest discovers it. Shared fixtures are defined in `tests/conftest.py`;
request them as function arguments without importing them.

Use `client` for a normal, initially signed-out client. It's suitable for public
pages, testing login/signup, and checking that protected pages redirect visitors:

```python
def test_home_page(client):
    response = client.get("/")
    assert response.status_code == 200


def test_profile_requires_login(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?")
```

Use `authenticated_client` when a test needs a signed-in user. This fixture creates
a test user and signs in through `/login` before returning the client:

```python
def test_profile_page(authenticated_client):
    response = authenticated_client.get("/profile")
    assert response.status_code == 200
```

The client keeps cookies between requests within a test, so `client` also becomes
signed in if the test successfully posts to `/login` or `/signup`. Tests use a fresh
in-memory database for each test, separate from your local development database.

To run just one test file:

```bash
python -m pytest tests/test_screens.py
```

This command assumes your virtual environment is activated. On Windows without
activation, use `.\.venv\Scripts\python.exe -m pytest tests/test_screens.py`.

## Run with Docker

```bash
docker build -t skills-marketplace .
docker run -p 5001:5001 skills-marketplace
```

The container loads the skill catalog and the demo accounts on start, then serves the app
at http://127.0.0.1:5001. Each new container starts with fresh demo data. This is for trying
and grading the app, not for a real deployment: the demo accounts share a public password.

## Layout

```
run.py              starts the app
Makefile            setup, dev and test shortcuts
app/__init__.py     create_app(): config, database, blueprints
app/config.py       secret key and database URL
app/routes.py       pages
app/templates/      Jinja pages, all extend base.html
app/static/css/     shared and page-specific stylesheets
tests/              pytest tests
.github/            CI and the PR template
```

Shared styles live in `app/static/css/base.css` and `components.css`. Templates
load page-specific styles through the `page_styles` block after these shared files.
Keep reusable controls in `components.css` and page rules in the relevant stylesheet.

## How we work

- One branch per issue, e.g. `feature/login`. Never push to `main` directly.
- Open a PR, fill in the template, get one approval and green CI, then merge.
- MVPs are tagged `mvp-1`, `mvp-2`, `mvp-3`.
