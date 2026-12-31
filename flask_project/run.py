from whereiam.maintenance import update_database

from whereiam import create_app
from whereiam.seed import seed_if_empty


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        update_database()
        seed_if_empty()
    app.run(host="127.0.0.1", port=8000, use_reloader=False)
