"""Start the Clinic Wait Time app.

    python run.py                 # http://127.0.0.1:5050
    python run.py --reset-demo    # fresh demo data built around the current time
"""
import argparse

from clinic import create_app
from clinic.db import get_db
from clinic.helpers import clock
from clinic.seed import reset_demo


def main():
    parser = argparse.ArgumentParser(description="Clinic Wait Time")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--reset-demo", action="store_true", help="wipe the database and reload demo data")
    parser.add_argument("--debug", action="store_true", help="Flask debug mode (local development only)")
    args = parser.parse_args()

    app = create_app()
    if args.reset_demo:
        with app.app_context():
            reset_demo(get_db(), clock())
        print("Demo data reset.")
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
