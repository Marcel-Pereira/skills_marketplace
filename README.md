# Skills Marketplace

CS162 final project. A Flask app where people post what they want to learn or teach.

## Run locally

Use Python 3.12. On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m flask --app app seed
python run.py
```

On Windows (PowerShell), you can run the virtual environment's Python directly:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app seed
.\.venv\Scripts\python.exe run.py
```

Then open http://127.0.0.1:5001.

### Load the skill catalog

Run the seed command before using a fresh installation. It loads the fixed
categories and skills used by onboarding, profiles and dashboard filters.
Running it again adds any missing catalog entries and keeps existing accounts
and saved choices.

For an old development database created before skill categories were added,
stop the app and move the SQLite file (by default `instance/skills.db`) to a
backup location. Run the seed command to create a fresh test database.
For databases that already have skill categories, follow the upgrade steps below.

### Try the app with demo accounts

`python run.py` loads the skill catalog and the security questions every time it
starts (it only adds what is missing, and never deletes anything). To also create
six fake users with teach/learn skills that overlap, so matching and filters have
something to show, start the app with:

```bash
python demo_run.py     # or: make demo
```

Equivalent for `flask run`: `python -m flask --app app seed --demo`. It is safe to
run again: accounts that already exist are skipped and never changed.

| Username | Email | Teaches | Learns |
|---|---|---|---|
| ana | ana@example.com | Python, Flask, SQL | Guitar, Photography, Japanese |
| ben | ben@example.com | Guitar, Piano, Music Theory | Python, Spanish, Chess |
| carla | carla@example.com | Spanish, Cooking, Photography | Flask, Yoga, English |
| dev | dev@example.com | Japanese, Chess, Yoga | SQL, Guitar, Cooking |
| emma | emma@example.com | English, Public Speaking, Graphic Design | Spanish, Piano, Python |
| gina | gina@example.com | Woodworking, Knitting, Origami | Astronomy, Latin, Surfing |

Every demo account has the password `demo-password`, and the answer `demo` to the
first security question ("What was the name of your first pet?"). Ana and Ben fit
each other, Gina fits nobody, and you can still sign up with your own account.
These logins are public, so use `run.py` (not `demo_run.py`) for anything real.

If the app fails with `no such column`, the database file was created by an older
version: stop the app, move `instance/skills.db` away and start it again.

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
make dev    # start the app on port 5001 with hot reload
make demo   # same, with the demo users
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

The container starts `demo_run.py`, so it comes with the demo accounts above (open
http://127.0.0.1:5001 and sign in as `ana` / `demo-password`). The database lives
inside the container and is created again, with the demo users, on every new
container. To start without demo accounts, change `CMD` in the `Dockerfile` to
`run.py`.

## Layout

```
run.py              starts the app (loads the catalog first)
demo_run.py         starts the app with the demo users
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
