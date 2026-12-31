"""Program code and an on-demand Python may live in separate folders."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from genesis.music.runtime import Runner


class ProgramLayoutTests(unittest.TestCase):
    def test_reaches_admission_without_a_backend_folder_beside_python(self):
        class AdmissionReached(Exception):
            pass
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            runtime = root/'data/runtime'
            runtime.mkdir(parents=True)
            runner = Runner({'runtime': runtime, 'sdk': root/'engine', 'models': root/'models'}, root/'work')
            process = Mock(pid=32100)
            process.poll.return_value = None
            def call(route, payload=None, timeout=2):
                if route == '/minigene/music-owner':
                    return {'pid': process.pid, 'nonce': runner.nonce}
                if route == '/prompt':
                    raise AdmissionReached()
                raise AssertionError(route)
            runner.call = call
            with patch('genesis.music.runtime.health', return_value={'ready': True}), patch('genesis.music.runtime.subprocess.Popen', return_value=process), patch('genesis.video.minimax_h3.ws_client.Events') as events:
                with self.assertRaises(AdmissionReached):
                    runner.run({'caption': 'Original instrumental test', 'duration_seconds': 10, 'seed': 31})
                events.assert_called_once()
                events.return_value.close.assert_called_once()
            self.assertFalse((runtime.parent/'backend').exists())


if __name__ == '__main__':
    unittest.main()
