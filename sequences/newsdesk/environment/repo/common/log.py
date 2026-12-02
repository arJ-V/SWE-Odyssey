"""One-line JSON logs, so CloudWatch queries can filter on fields."""

import json
import sys


def _emit(level, message, fields):
    print(json.dumps({"level": level, "message": message, **fields}, sort_keys=True, default=str), file=sys.stdout, flush=True)


def info(message, **fields):
    _emit("info", message, fields)


def warning(message, **fields):
    _emit("warning", message, fields)


def error(message, **fields):
    _emit("error", message, fields)
