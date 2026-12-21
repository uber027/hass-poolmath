#!/usr/bin/env python3
"""Inspect Pool Math history structure locally without exporting response values."""

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from getpass import GetPassWarning, getpass
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener
import warnings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
# Public field labels from the integration and common JSON structure labels.
# These labels are safe to retain but do not imply that the history API uses them.
PUBLIC_FIELDS = frozenset(
    {
        'pools',
        'pool',
        'overview',
        'id',
        'userId',
        'poolId',
        'name',
        'type',
        'logType',
        'data',
        'items',
        'records',
        'logs',
        'recentLogs',
        'history',
        'timestamp',
        'date',
        'time',
        'createdAt',
        'updatedAt',
        'notes',
        'value',
        'unit',
        'amount',
        'fc',
        'cc',
        'ph',
        'ta',
        'ch',
        'cya',
        'salt',
        'fcTs',
        'ccTs',
        'phTs',
        'taTs',
        'chTs',
        'cyaTs',
        'saltTs',
    }
)
DATE_PREFIX = re.compile(r'^[0-9]{4}-[0-9]{2}-[0-9]{2}(?=$|[T ])')
# Use a plausible recording window so ordinary chemistry readings stay numeric.
MIN_EPOCH_SECONDS = 946684800  # 2000-01-01 UTC
MAX_EPOCH_SECONDS = 4102444800  # 2100-01-01 UTC
JSON_TYPES = {
    type(None): 'null',
    bool: 'boolean',
    int: 'integer',
    float: 'number',
    str: 'string',
    dict: 'object',
    list: 'array',
}


class NoRedirects(HTTPRedirectHandler):
    """Keep the private share URL on the expected API host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def load_response(input_path):
    """Read one response from disk or fetch it with a privately entered code."""
    code = None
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
    return json.loads(raw), code


def scalar_strings(value):
    """Find string values that may also be used as dictionary keys."""
    if isinstance(value, dict):
        for child in value.values():
            yield from scalar_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from scalar_strings(child)
    elif isinstance(value, str):
        yield value.strip().casefold()


def timestamp_format(value):
    """Recognize date strings and likely Unix timestamps by range."""
    if type(value) in (int, float):
        if MIN_EPOCH_SECONDS <= value < MAX_EPOCH_SECONDS:
            return 'unix_seconds'
        if MIN_EPOCH_SECONDS * 1000 <= value < MAX_EPOCH_SECONDS * 1000:
            return 'unix_milliseconds'
    if isinstance(value, str) and DATE_PREFIX.match(value):
        try:
            if len(value) == 10:
                date.fromisoformat(value)
                return 'iso_date'
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return (
            'iso_datetime_with_offset'
            if parsed.utcoffset() is not None
            else 'iso_datetime_without_offset'
        )
    return None


def describe_values(values, public_fields):
    """Aggregate values at the same path without emitting response contents."""
    grouped = defaultdict(list)
    formats = Counter()
    for value in values:
        grouped[JSON_TYPES[type(value)]].append(value)
        if fmt := timestamp_format(value):
            formats[fmt] += 1

    result = {'types': {kind: len(members) for kind, members in grouped.items()}}
    if 'null' in grouped:
        result['nullable'] = True
    if formats:
        result['timestamp_formats'] = dict(formats)
    if 'object' in grouped:
        result['objects'] = describe_objects(grouped['object'], public_fields)
    if arrays := grouped.get('array'):
        items = [item for array in arrays for item in array]
        result['arrays'] = {
            'length_counts': dict(Counter(map(len, arrays))),
            'item_count': len(items),
            'record_count': sum(isinstance(item, dict) for item in items),
            'items': describe_values(items, public_fields),
        }
    return result


def describe_objects(objects, public_fields):
    """Group fields and count record variants by field names and JSON types."""
    aliases = {}
    fields = defaultdict(list)
    variants = Counter()
    for obj in objects:
        signature = []
        for key, value in obj.items():
            if key in public_fields:
                label = key
            else:
                # Aliases are scoped to these sibling records and are never derived
                # from the contents of a private key.
                label = aliases.setdefault(key, f'$field_{len(aliases) + 1}')
            fields[label].append(value)
            signature.append((label, JSON_TYPES[type(value)]))
        variants[tuple(sorted(signature))] += 1

    return {
        'count': len(objects),
        'anonymized_field_count': len(aliases),
        'fields': {
            label: {'present': len(values), **describe_values(values, public_fields)}
            for label, values in fields.items()
        },
        'variants': [
            {'count': count, 'fields': dict(signature)}
            for signature, count in sorted(variants.items())
        ],
    }


def describe(payload, share_code=None):
    """Describe one JSON document using static labels or synthetic aliases."""
    private_names = set(scalar_strings(payload))
    if share_code:
        private_names.add(share_code.casefold())
    public_fields = {
        key for key in PUBLIC_FIELDS if key.casefold() not in private_names
    }
    return describe_values([payload], public_fields)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--input', type=Path, help='Inspect a locally saved JSON response'
    )
    args = parser.parse_args()
    try:
        payload, code = load_response(args.input)
        print(json.dumps(describe(payload, code), indent=2, sort_keys=True))
    except HTTPError as exc:
        print(f'Pool Math returned HTTP {exc.code}.', file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, RecursionError, EOFError, GetPassWarning):
        print(
            'Unable to inspect the response. Check the local file, share code, or connection.',
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
