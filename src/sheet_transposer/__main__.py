"""Entry point: without arguments the window opens, with arguments the command line runs."""

import sys


def main() -> int:
    from . import netguard

    netguard.install()  # first thing: from here on no Python code can reach another computer
    if len(sys.argv) > 1:
        from .cli import main as cli_main

        return cli_main(sys.argv[1:])
    from .app import main as app_main

    return app_main()


if __name__ == "__main__":
    sys.exit(main())
