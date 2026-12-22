import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="browser scoring logic requires Node")
def test_comparison_scores_tools_at_equal_recording_weight():
    script = """
      const {comparisonTotals, shuffleComparison} = require('./desk/ui/comparison.js');
      const clip = (source, postable, seconds, matches) => ({source, vote: {postable, seconds, matches}});
      const first = {moments: ['jump', 'crash', 'near miss'], clips: [
        clip('Storydesk', true, 60, [0]), clip('Storydesk', false, 30, [0, 1]),
        clip('OpusClip', false, 10, [1])
      ]};
      const second = {moments: ['landing'], clips: [clip('OpusClip', false, 90, [])]};
      const rounds = [first, second];
      const ids = shuffleComparison(['a', 'b', 'c']).sort();
      console.log(JSON.stringify([comparisonTotals(rounds, 'Storydesk'), comparisonTotals(rounds, 'OpusClip'), ids]));
    """
    output = subprocess.check_output(
        ["node", "-e", script], cwd=Path(__file__).resolve().parents[1], text=True
    )
    assert json.loads(output) == [
        {"perRecording": 0.5, "minutes": 1.5, "misses": 2},
        {"perRecording": 0, "minutes": None, "misses": 3},
        ["a", "b", "c"],
    ]
