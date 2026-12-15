import json
from pathlib import Path

import pytest
from django.test import SimpleTestCase

BACKEND = Path(__file__).resolve().parents[1]
BASELINE = BACKEND / 'contracts' / 'schemas' / 'openapi.baseline.json'

pytestmark = pytest.mark.contract


class OpenApiBaselineTests(SimpleTestCase):
    def test_baseline_is_present_and_structurally_valid(self):
        self.assertTrue(BASELINE.exists(), f'missing contract baseline: {BASELINE}')
        document = json.loads(BASELINE.read_text(encoding='utf-8'))
        self.assertIn('openapi', document)
        self.assertIn('paths', document)
        self.assertIsInstance(document['paths'], dict)
        self.assertGreater(len(document['paths']), 0)
        for path, operations in document['paths'].items():
            with self.subTest(path=path):
                self.assertIsInstance(operations, dict)
