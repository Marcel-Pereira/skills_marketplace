"""Start the app with `python run.py`. The catalog and security questions are loaded first."""
from app import create_app
from app.seed import seed_reference_data

app = create_app()


def start():
    """Load the data the app needs, then serve it. Nothing is ever deleted.

    This only runs when the file is executed, not when it is imported: commands like
    `flask --app run upgrade-db` import this module on a database that may still have an
    old schema, and seeding it first would fail.
    """
    with app.app_context():
        seed_reference_data()  # a no-op when everything is already there
    # 0.0.0.0 so the app is reachable from outside a Docker container
    app.run(host="0.0.0.0", port=5001, debug=True)


if __name__ == "__main__":
    start()
