"""Synthetic tests for the standalone history structure inspector."""

from io import BytesIO
import json
from unittest.mock import Mock

import pytest

from scripts import inspect_history_schema as inspector


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('2025-02-03T04:05:06Z', 'iso_datetime_with_offset'),
        ('2025-02-03T04:05:06.25-08:00', 'iso_datetime_with_offset'),
        ('2025-02-03T04:05:06', 'iso_datetime_without_offset'),
        ('2024-02-29', 'iso_date'),
        ('2025-02-29', None),
        ('2025-02-03T99:00:00Z', None),
        ('a note on 2025-02-03', None),
        (1738555506, 'unix_seconds'),
        (1738555506.25, 'unix_seconds'),
        (1738555506250, 'unix_milliseconds'),
        (4102444800, None),
        (7.2, None),
        (True, None),
        (None, None),
    ],
)
def test_timestamp_formats(value, expected):
    assert inspector.timestamp_format(value) == expected


def test_private_values_and_keys_are_never_exported():
    report = inspector.describe(
        {
            'records': [
                {
                    'userId': 'fixture-private-user',
                    'notes': 'fixture-private-note',
                    'name': 'VALUE',  # A private value that is also a public key.
                    'value': 987.123,
                    'salt': 3050,  # Synthetic share code collides with a public key.
                    'privateMap': {
                        'fixture-private-user': {'fc': 9.125},
                        'fixture-private-code': {'ph': 7.25},
                        'user@example.invalid': {'ph': 7.25},
                        'e01ed89b-29b7-4e62-992d-92474dd05ff4': {},
                    },
                }
            ]
        },
        share_code='salt',
    )
    exported = json.dumps(report)
    for original in (
        'fixture-private-user',
        'fixture-private-code',
        'fixture-private-note',
        'user@example.invalid',
        'e01ed89b-29b7-4e62-992d-92474dd05ff4',
        'privateMap',
        'VALUE',
        '"value"',
        '"salt"',
        '987.123',
        '3050',
        '9.125',
        '7.25',
    ):
        assert original not in exported

    records = report['objects']['fields']['records']['arrays']['items']['objects']
    assert records['anonymized_field_count'] == 3
    private_map = records['fields']['$field_3']['objects']
    assert private_map['anonymized_field_count'] == 4
    assert private_map['fields']['$field_1']['objects']['fields']['fc']['types'] == {
        'number': 1
    }


def test_array_counts_variants_presence_and_nested_shapes():
    report = inspector.describe(
        {
            'records': [
                {'type': 'fixture-a', 'fc': 3.5, 'date': '2025-01-03', 'items': [True]},
                {
                    'type': 'fixture-a',
                    'fc': 5.5,
                    'date': '2025-01-04',
                    'items': [False, None],
                },
                {'type': 'fixture-b', 'fc': None, 'items': []},
                {'type': 'fixture-c', 'data': {'value': 2}},
                None,
            ]
        }
    )
    array = report['objects']['fields']['records']['arrays']
    assert array['length_counts'] == {5: 1}
    assert array['item_count'] == 5
    assert array['record_count'] == 4
    assert array['items']['types'] == {'object': 4, 'null': 1}
    records = array['items']['objects']
    assert records['count'] == 4
    assert {
        tuple(variant['fields'].items()): variant['count']
        for variant in records['variants']
    } == {
        (
            ('date', 'string'),
            ('fc', 'number'),
            ('items', 'array'),
            ('type', 'string'),
        ): 2,
        (('fc', 'null'), ('items', 'array'), ('type', 'string')): 1,
        (('data', 'object'), ('type', 'string')): 1,
    }
    fields = records['fields']
    assert fields['fc'] == {
        'present': 3,
        'types': {'number': 2, 'null': 1},
        'nullable': True,
    }
    assert fields['date']['timestamp_formats'] == {'iso_date': 2}
    assert fields['items']['arrays']['length_counts'] == {1: 1, 2: 1, 0: 1}
    assert fields['items']['arrays']['items']['types'] == {'boolean': 2, 'null': 1}
    assert fields['data']['objects']['fields']['value']['present'] == 1


def test_file_mode_automatically_exports_schema(tmp_path, monkeypatch, capsys):
    response = tmp_path / 'private-response.json'
    response.write_text('{"records": [{"unlistedField": null}]}', encoding='utf-8')
    monkeypatch.setattr(
        'sys.argv', ['inspect_history_schema.py', '--input', str(response)]
    )
    monkeypatch.setattr(
        inspector, 'getpass', Mock(side_effect=AssertionError('unexpected prompt'))
    )
    assert inspector.main() == 0
    captured = capsys.readouterr()
    assert captured.err == ''
    assert 'unlistedField' not in captured.out
    arrays = json.loads(captured.out)['objects']['fields']['records']['arrays']
    assert arrays['items']['objects']['fields']['$field_1']['nullable'] is True


def test_interactive_mode_with_mocked_endpoint(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['inspect_history_schema.py'])
    prompt = Mock(return_value='synthetic-code')
    monkeypatch.setattr(inspector, 'getpass', prompt)
    opener = Mock()
    opener.open.return_value = BytesIO(
        b'{"records": [{"notes": "synthetic private note"}]}'
    )
    monkeypatch.setattr(inspector, 'build_opener', Mock(return_value=opener))

    assert inspector.main() == 0
    prompt.assert_called_once()
    opener.open.assert_called_once_with(
        'https://api.poolmathapp.com/share/synthetic-code.json?recentLogs=100',
        timeout=15,
    )
    captured = capsys.readouterr()
    assert captured.err == ''
    assert 'synthetic-code' not in captured.out
    assert 'synthetic private note' not in captured.out
    assert isinstance(json.loads(captured.out), dict)


def test_invalid_json_error_does_not_include_body(tmp_path, monkeypatch, capsys):
    response = tmp_path / 'private-response.json'
    response.write_text('{"notes": "synthetic private note"', encoding='utf-8')
    monkeypatch.setattr(
        'sys.argv', ['inspect_history_schema.py', '--input', str(response)]
    )
    assert inspector.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'synthetic private note' not in captured.err
