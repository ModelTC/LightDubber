import unittest

import numpy as np

from runtime.languages import SOURCE_LANGUAGES
from stages.recognition.alignment import displaced_phrase_candidates, realign_displaced_phrases
from stages.recognition.utils import SAMPLE_RATE, label_words, sentence_segments
from stages.speakers.bind import speech_turns


PHRASES = {
    "zh": ("我今天", "会回家。", "好。"),
    "yue": ("我今晚", "會返屋企。", "好。"),
    "en": ("I will ", "come home.", "Okay."),
    "ja": ("タキくん", "がいる。", "はい。"),
    "ko": ("저는 ", "집에 가요.", "네."),
    "de": ("Ich komme ", "heute nach Hause.", "Ja."),
    "fr": ("Je rentre ", "à la maison.", "Oui."),
    "ru": ("Я возвращаюсь ", "домой.", "Да."),
    "pt": ("Eu volto ", "para casa.", "Sim."),
    "es": ("Yo vuelvo ", "a casa.", "Sí."),
    "it": ("Io torno ", "a casa.", "Sì."),
}


class MultilingualBoundaries(unittest.TestCase):
    def test_local_realign_and_safe_fallback_for_every_source_language(self):
        self.assertEqual(PHRASES.keys(), SOURCE_LANGUAGES.keys())
        clip = np.zeros(4 * SAMPLE_RATE, dtype=np.float32)
        first_voice = {"speaker_id": "a", "start": 1., "end": 1.23}
        second_voice = {"speaker_id": "b", "start": 1.9, "end": 2.95}
        for language, (head, tail, reaction) in PHRASES.items():
            with self.subTest(language=language):
                words = [{"word": head, "start": .95, "end": 1.34},
                         {"word": tail, "start": 2.7, "end": 2.86}]
                sentence = head + tail
                candidates = displaced_phrase_candidates(words, [first_voice], 4.)
                self.assertEqual(len(candidates), 1)
                retry_text = "滝くんがいる。" if language == "ja" else sentence
                def aligned(_clip, _text, _language):
                    return [{"word": head, "start": .32, "end": .69},
                            {"word": tail, "start": .69, "end": .98}]
                corrected, log = realign_displaced_phrases(
                    words, candidates, clip, language,
                    lambda *_: {"transcription": retry_text}, aligned)
                self.assertEqual(log[0]["status"], "applied")
                self.assertEqual([row["text"] for row in sentence_segments(corrected, sentence)], [sentence])
                with_rival = displaced_phrase_candidates(words, [first_voice, second_voice], 4.)
                retained, _ = realign_displaced_phrases(
                    words, with_rival, clip, language,
                    lambda *_: {"transcription": head}, aligned)
                self.assertEqual(retained, words)
                segmented = label_words({"aligned_segments": sentence_segments(words, sentence)},
                                        [first_voice, second_voice])
                self.assertEqual([row["speaker_id"] for row in speech_turns({"segments": segmented})], ["a", "b"])
                self.assertTrue(all(row["source_asr_text"] == sentence for row in segmented))
                repeated = [{"word": reaction, "start": 1., "end": 1.3},
                            {"word": reaction, "start": 2., "end": 2.3}]
                self.assertEqual(len(sentence_segments(repeated, reaction * 2)), 2)
