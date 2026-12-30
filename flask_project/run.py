from flask_migrate import upgrade

from whereiam import create_app
from whereiam.legacy import seed_if_empty


if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        upgrade()
        seed_if_empty()
    app.run(host="127.0.0.1", port=8000, use_reloader=False)
