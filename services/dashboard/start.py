"""Start Streamlit with the slow imports already done, so a new dashboard copy does not make its first user wait."""
import sys

import altair  # noqa: F401
import pandas  # noqa: F401
import psycopg  # noqa: F401
import pyarrow  # noqa: F401
import redis  # noqa: F401
from streamlit.web import cli

import libs.report  # noqa: F401

sys.argv = ["streamlit", "run", "app.py", *sys.argv[1:]]
sys.exit(cli.main())
