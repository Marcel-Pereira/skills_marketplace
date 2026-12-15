# Skills Marketplace

Skills Marketplace is a Flask web app where people learn what they're curious about and teach what they know. Users find matching partners, chat, and schedule lessons. A point system keeps teaching and learning in balance.

## Set up the virtual environment

Requires Python 3.12. From the project root, create `.venv` once and activate it:

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Reactivate `.venv` whenever you open a new terminal. All commands below assume it is
active. Install the dependencies:

```bash
python -m pip install -r requirements.txt
```

## Start the app

With Make (requires GNU Make):

```bash
make seed-demo
make dev
```

Or with Python:

```bash
python -m flask --app app seed-demo
python run.py
```

Open [localhost:5001](http://127.0.0.1:5001).

Skip `seed-demo` to start without demo accounts. `run.py` loads the skill catalog and
security questions automatically.

### With Docker

```bash
docker build -t skills-marketplace .
docker run -p 5001:5001 skills-marketplace
```

The container loads demo data and starts the development server on port 5001.

## Run tests

With Make:

```bash
make test
```

Or with Python:

```bash
python -m pytest
```

Run a single feature's tests with `python -m pytest tests/test_dashboard.py`.

### Writing tests

Use the `client` fixture for signed-out requests and `authenticated_client` for
signed-in requests. For example, signed-out visitors to the home page go to login.

```python
def test_home_page(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
```

Group tests by the feature they exercise. Give each case one observable behavior
and its own starting state. The shared app fixture gives each parameterized case
a fresh in-memory database. Use fixtures and `lesson_helpers.py` for prerequisites
so tests can run independently. Assert results, permissions, and saved state.
For failed writes, check that saved data stays intact and a later operation succeeds.

## Flask / Click commands

| Command | Make equivalent | Purpose |
|---|---|---|
| `python -m flask --app app seed` | `make seed` | Load the skill catalog and five recovery questions |
| `python -m flask --app app seed-demo` | `make seed-demo` | Load the catalog plus demo accounts, skill listings, chats, and lessons |
| `python -m flask --app app upgrade-db` | — | Manually upgrade specific fields in an older development database |

`upgrade-db` is a manual migration helper for databases created by older development
versions. It adds missing birth-date, points, and password-recovery columns to
`users`, and ensures the security-question table and default questions exist.
Existing columns and values are left unchanged.

Fresh databases already get the current schema when the app starts, so normal setup
does not need this command. It only handles those specific additions; future model
changes need their own migration. Back up existing data before running it.

## Seed data

The skill catalog and recovery questions are defined in `app/seed.py`. Demo data in
`app/demo_data.py` adds 17 accounts with teaching and learning skills, messages, and
lessons in requested, scheduled, completed, and cancelled states.

All demo accounts use password **`demo1234`** and security answer **`demo`**.

Usernames: `demo`, `broke`, `mateo`, `carmen`, `linh`, `jiwoo`, `amara`, `hiroshi`,
`priya`, `lucas`, `sofia`, `omar`, `chloe`, `noah`, `fatima`, `alex`, and
`maria fernanda gonzalez`.

Start with `demo` for populated screens or `broke` for zero available points.
`alex` has no optional profile details, `fatima` has a long bio, and
`maria fernanda gonzalez` has a long username. Use a private browser window to sign
in as a second person and try both sides of a lesson.

Both seed commands preserve existing accounts when rerun. Lesson times are relative
to the first demo load. To reset disposable data, stop the app, delete the default
database at `instance/skills.db`, and rerun `seed-demo`.
