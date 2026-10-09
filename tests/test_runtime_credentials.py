import io
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from pipeline.runtime import hydrate_credentials


class RuntimeCredentialHydrationTests(unittest.TestCase):
    def test_runtime_stdin_overrides_stale_inherited_fish_credentials(self):
        with patch.dict(
            os.environ,
            {
                'FISH_AUDIO_API_KEY': 'stale-key',
                'FISH_AUDIO_REFERENCE_ID': 'stale-reference',
            },
            clear=False,
        ):
            changed = hydrate_credentials(io.StringIO(
                '{"FISH_AUDIO_API_KEY":"fresh-key","FISH_AUDIO_REFERENCE_ID":"fresh-reference"}'
            ))
            self.assertEqual(os.environ['FISH_AUDIO_API_KEY'], 'fresh-key')
            self.assertEqual(os.environ['FISH_AUDIO_REFERENCE_ID'], 'fresh-reference')
            self.assertEqual(
                set(changed),
                {'FISH_AUDIO_API_KEY', 'FISH_AUDIO_REFERENCE_ID'},
            )

    def test_unspecified_fish_credential_keeps_existing_environment_value(self):
        with patch.dict(
            os.environ,
            {
                'FISH_AUDIO_API_KEY': 'existing-key',
                'FISH_AUDIO_REFERENCE_ID': 'stale-reference',
            },
            clear=False,
        ):
            changed = hydrate_credentials(io.StringIO(
                '{"FISH_AUDIO_REFERENCE_ID":"fresh-reference"}'
            ))
            self.assertEqual(os.environ['FISH_AUDIO_API_KEY'], 'existing-key')
            self.assertEqual(os.environ['FISH_AUDIO_REFERENCE_ID'], 'fresh-reference')
            self.assertEqual(changed, ['FISH_AUDIO_REFERENCE_ID'])


    def test_runtime_stdin_does_not_require_eof_after_complete_json(self):
        class OpenPipeLikeStream:
            def __init__(self, payload):
                self.payload = payload
                self.offset = 0

            def read(self, size=1):
                if size != 1:
                    raise AssertionError('credential reader must use framed incremental reads')
                if self.offset >= len(self.payload):
                    raise AssertionError('reader waited past complete JSON for EOF')
                value = self.payload[self.offset:self.offset + 1]
                self.offset += 1
                return value

        with patch.dict(os.environ, {}, clear=True):
            changed = hydrate_credentials(OpenPipeLikeStream(
                '{"FISH_AUDIO_API_KEY":"fresh-key","FISH_AUDIO_REFERENCE_ID":"fresh-reference"}'
            ))
            self.assertEqual(
                set(changed),
                {'FISH_AUDIO_API_KEY', 'FISH_AUDIO_REFERENCE_ID'},
            )
            self.assertEqual(os.environ['FISH_AUDIO_API_KEY'], 'fresh-key')
            self.assertEqual(os.environ['FISH_AUDIO_REFERENCE_ID'], 'fresh-reference')


    def test_runtime_stdin_can_hydrate_direct_youtube_credentials(self):
        with patch.dict(os.environ, {}, clear=True):
            changed = hydrate_credentials(io.StringIO(
                '{"YOUTUBE_CLIENT_ID":"client","YOUTUBE_CLIENT_SECRET":"secret",'
                '"YOUTUBE_REFRESH_TOKEN_FINANCE":"refresh"}'
            ))
            self.assertEqual(
                set(changed),
                {'YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN_FINANCE'},
            )
            self.assertEqual(os.environ['YOUTUBE_CLIENT_ID'], 'client')
            self.assertEqual(os.environ['YOUTUBE_CLIENT_SECRET'], 'secret')
            self.assertEqual(os.environ['YOUTUBE_REFRESH_TOKEN_FINANCE'], 'refresh')

if __name__ == '__main__':
    unittest.main()
