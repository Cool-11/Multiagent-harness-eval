"""Read one regex from stdin inside a disposable Python container, emit booleans only."""
import json
import re
import sys

cases = [
    ('192.168.1.2 connected 2024-05-17', ['2024-05-17']),
    ('2024-05-17 connected 192.168.1.2', ['2024-05-17']),
    ('10.0.0.5 sent 2024-05-17 received 2024-05-18', ['2024-05-18']),
    ('10.0.0.256 connected 2024-05-17', []),
    ('010.0.0.1 connected 2024-05-17', []),
    ('10.0.0.1 connected 2024-04-31', []),
    ('10.0.0.1 connected 2023-02-29', ['2023-02-29']),
    ('10.0.0.1 connected X2024-05-17Z', []),
    ('x10.0.0.1 connected 2024-05-17', []),
    ('2024-05-17 disconnected\n10.0.0.1 connected', []),
]
try:
    pattern = re.compile(sys.stdin.read().strip(), re.MULTILINE)
    print(json.dumps([pattern.findall(text) == expected for text, expected in cases]))
except re.error:
    print('null')
