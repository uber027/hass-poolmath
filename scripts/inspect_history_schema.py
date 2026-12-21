#!/usr/bin/env python3
"""Inspect Pool Math history structure locally without exporting response values."""

import argparse
from datetime import datetime
from getpass import GetPassWarning, getpass
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener
import warnings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
FIELD_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_-]{0,63}')


class NoRedirects(HTTPRedirectHandler):
    """Keep the private share URL on the expected API host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def load_response(input_path):
    """Read one response from disk or fetch it with a privately entered code."""
    if input_path is not None:
        with input_path.open('rb') as source:
            raw = source.read(MAX_RESPONSE_BYTES + 1)
    else:
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            code = getpass('Pool Math share code (hidden): ').strip()
        if not re.fullmatch(r'[A-Za-z0-9-]+', code):
            raise ValueError('Invalid share code format')
        url = f'https://api.poolmathapp.com/share/{code}.json?recentLogs=100'
        with build_opener(NoRedirects()).open(url, timeout=15) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError('Response exceeds size limit')
    return json.loads(raw)


def field_candidates(value):
    """Find keys that could be schema fields, including keys in array members."""
    if isinstance(value, dict):
        for key, child in value.items():
            if FIELD_NAME.fullmatch(key):
                yield key
            yield from field_candidates(child)
    elif isinstance(value, list):
        for child in value:
            yield from field_candidates(child)


def describe(value, allowed_fields):
    """Report object structure and array member shapes without scalar values."""
    if isinstance(value, dict):
        fields = {
            key: describe(child, allowed_fields)
            for key, child in value.items()
            if key in allowed_fields
        }
        result = {'fields': fields}
        if excluded := len(value) - len(fields):
            result['omitted_fields'] = excluded
        return result
    if isinstance(value, list):
        shapes = {
            json.dumps(describe(child, allowed_fields), sort_keys=True)
            for child in value
        }
        return {'items': [json.loads(shape) for shape in sorted(shapes)]}
    if value is None:
        return 'null'
    if isinstance(value, str):
        if re.match(r'^\d{4}-\d{2}-\d{2}T', value):
            try:
                timestamp = datetime.fromisoformat(value)
            except ValueError:
                pass
            else:
                return 'ISO 8601 datetime' if timestamp.utcoffset() is not None else 'datetime without offset'
        return 'string'
    return {bool: 'boolean', int: 'integer', float: 'number'}[type(value)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, help='Inspect a locally saved JSON response')
    parser.add_argument('--fields', help='Comma-separated list of reviewed schema field names')
    args = parser.parse_args()
    try:
        payload = load_response(args.input)
        approved = args.fields
        if approved is None:
            if not sys.stdin.isatty() or not sys.stderr.isatty():
                parser.error('Use an interactive terminal or pass reviewed names with --fields.')
            candidates = sorted(set(field_candidates(payload)))
            print('Candidate keys may include private identifiers. Review locally.', file=sys.stderr)
            print(', '.join(candidates), file=sys.stderr)
            print('Enter only schema field names, separated by commas: ', end='', file=sys.stderr, flush=True)
            approved = input()
        fields = {field.strip() for field in approved.split(',') if field.strip()}
        if any(not FIELD_NAME.fullmatch(field) for field in fields):
            parser.error('Approved field names must be identifier-like keys.')
        print(json.dumps(describe(payload, fields), indent=2, sort_keys=True))
    except HTTPError as exc:
        print(f'Pool Math returned HTTP {exc.code}.', file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, RecursionError, EOFError, GetPassWarning):
        print('Unable to inspect the response. Check the local file, share code, or connection.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
