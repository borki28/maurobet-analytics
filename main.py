import sys

from maurobet.ui import run_app

if __name__ == "__main__":
    web_mode = "--web" in sys.argv
    run_app(web=web_mode)
