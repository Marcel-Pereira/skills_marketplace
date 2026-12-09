"""Start the app. Run `python run.py`; `python demo_run.py` does the same with demo users."""
from app import create_app
from app.seed import seed_demo_users, seed_reference_data

app = create_app()


def start(demo=False):
    """Load the data the app needs, then serve it. Nothing is ever deleted.

    This only runs when a file is executed, not when it is imported: commands like
    `flask --app run upgrade-db` import this module on a database that may still have an
    old schema, and seeding it first would fail.
    """
    with app.app_context():
        seed_reference_data()  # catalog and security questions; a no-op when already there
        if demo:
            seed_demo_users()  # skips accounts that already exist
    # 0.0.0.0 so the app is reachable from outside a Docker container
    app.run(host="0.0.0.0", port=5001, debug=True)


if __name__ == "__main__":
    start()
