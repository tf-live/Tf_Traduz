"""Ponto de entrada do executável."""
import multiprocessing
import sys

from tf_traduz.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
