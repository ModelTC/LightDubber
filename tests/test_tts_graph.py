import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace

import torch

from runtime.utils import write_json
from stages.speech.model import pending_qwen, qwen_batches, qwen_resume_request, qwen_token_limits
from stages.speech.utils import audio_signature


class QwenBatchTest(unittest.TestCase):
    def test_resume_preserves_batch_and_only_writes_requested_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            rows = []
            for i, seconds in enumerate((14, 10, 12, 15, 13)):
                ref = path / f"ref-{i}.wav"
                ref.write_bytes(bytes([i]))
                rows.append(dict(text=f"take {i}", path=str(path / f"{i}.wav"), reference=str(ref),
                                 reference_signature=audio_signature(ref), max_generation_seconds=seconds))
            batch = dict(model="model", language="en", device="cpu", rows=rows)
            saved = path / "request.json"
            write_json(saved, batch)
            self.assertEqual(qwen_batches(batch), [[1, 2, 4, 0], [3]])
            subset = {**batch, "rows": [rows[2]]}
            Path(rows[3]["reference"]).unlink()  # A different microbatch.
            resumed = qwen_resume_request(saved, subset)
            self.assertEqual(resumed["rows"], rows)
            self.assertEqual([pending_qwen(r, resumed["target_paths"]) for r in rows],
                             [False, False, True, False, False])
            Path(rows[1]["reference"]).write_bytes(b"replaced")
            self.assertEqual(qwen_resume_request(saved, subset), subset)
            changed = {**subset, "rows": [{**rows[2], "seed": 5}]}
            self.assertEqual(qwen_resume_request(saved, changed), changed)

    def test_sampler_caps_only_due_rows_and_restores_on_error(self):
        def generate(**kwargs):
            return kwargs["logits_processor"][0]

        talker = SimpleNamespace(config=SimpleNamespace(codec_eos_token_id=2), generate=generate)
        logits = torch.tensor([[1., 2., 3.]] * 3)
        with self.assertRaisesRegex(ValueError, "decode failed"):
            with qwen_token_limits(talker, [4, 9, 6]):
                processor = talker.generate()
                for step in range(9):
                    scores = processor(torch.zeros(3, step), logits.clone())
                    for row, due in enumerate((3, None, 5)):
                        expected = torch.tensor([-torch.inf, -torch.inf, 0.]) if step == due else logits[row]
                        torch.testing.assert_close(scores[row], expected)
                raise ValueError("decode failed")
        self.assertIs(talker.generate, generate)


@unittest.skipUnless(torch.cuda.is_available() and find_spec("qwen_tts"), "requires the local TTS CUDA environment")
class CodecGraphTest(unittest.TestCase):
    def test_graph_replay_preserves_sampling_and_returns_owned_tokens(self):
        from qwen_tts.core.models.configuration_qwen3_tts import Qwen3TTSTalkerCodePredictorConfig
        from qwen_tts.core.models.modeling_qwen3_tts import Qwen3TTSTalkerCodePredictorModelForConditionalGeneration
        from stages.speech.codec_graph import enable_codec_graph

        config = Qwen3TTSTalkerCodePredictorConfig(
            hidden_size=64, intermediate_size=128, head_dim=16, num_attention_heads=4, num_key_value_heads=2,
            num_hidden_layers=1, num_code_groups=4, vocab_size=128, attn_implementation="sdpa",
        )
        predictor = Qwen3TTSTalkerCodePredictorModelForConditionalGeneration(config, config).to("cuda", torch.bfloat16).eval()
        native_generate = predictor.generate
        enable_codec_graph(predictor)
        inputs = [torch.randn(batch, 2, 64, device="cuda", dtype=torch.bfloat16) for batch in (1, 1, 3, 1)]
        options = dict(max_new_tokens=3, do_sample=True, top_p=1.0, top_k=50, temperature=0.9,
                       output_hidden_states=True, return_dict_in_generate=True)
        with torch.inference_mode():
            torch.manual_seed(53)
            expected = [native_generate(inputs_embeds=x, **options).sequences for x in inputs]
            torch.manual_seed(53)
            actual = [predictor.generate(inputs_embeds=x, **options).sequences for x in inputs]
        for reference, output in zip(expected, actual):
            torch.testing.assert_close(reference, output)
