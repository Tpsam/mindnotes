"""Speaker diarization engine and STT alignment using sherpa-onnx."""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Union

from mindnotes.config import load_config
from mindnotes.stt.engine import TranscriptSegment
from mindnotes.stt.models import (
    get_diarization_paths,
    install_diarization_models,
    is_diarization_installed,
)


@dataclass
class DiarizationTurn:
    """A speech turn with speaker label, timestamps, and transcribed text."""
    speaker: str
    start: float
    end: float
    text: str = ""

    def format_timestamp(self) -> str:
        """Format start timestamp as [MM:SS] or [HH:MM:SS]."""
        total_seconds = int(self.start)
        h = total_seconds // 3600
        m = (total_seconds % 3600) // 60
        s = total_seconds % 60
        if h > 0:
            return f"[{h:02d}:{m:02d}:{s:02d}]"
        return f"[{m:02d}:{s:02d}]"


def align_stt_with_diarization(
    stt_segments: List[TranscriptSegment],
    diarization_turns: List[DiarizationTurn],
    default_speaker: str = "Speaker 1",
) -> List[DiarizationTurn]:
    """
    Assign speaker labels to STT segments using majority-overlap interval alignment,
    then merge consecutive utterances from the same speaker.
    """
    if not stt_segments:
        return []

    if not diarization_turns:
        # Fallback if no diarization available: single speaker
        merged_text = " ".join(s.text.strip() for s in stt_segments if s.text.strip())
        return [
            DiarizationTurn(
                speaker=default_speaker,
                start=stt_segments[0].start,
                end=stt_segments[-1].end,
                text=merged_text,
            )
        ]

    # 1. Assign each STT segment to the speaker with maximum overlapping time
    last_known_speaker = default_speaker
    for stt in stt_segments:
        speaker_overlap: dict[str, float] = defaultdict(float)
        for d_turn in diarization_turns:
            overlap = max(0.0, min(stt.end, d_turn.end) - max(stt.start, d_turn.start))
            if overlap > 0.0:
                speaker_overlap[d_turn.speaker] += overlap

        if speaker_overlap:
            best_speaker = max(speaker_overlap.items(), key=lambda x: x[1])[0]
            stt.speaker = best_speaker
            last_known_speaker = best_speaker
        else:
            # If no direct overlap (e.g. short utterance between boundaries), find nearest turn
            closest_turn = min(
                diarization_turns,
                key=lambda dt: min(abs(dt.start - stt.end), abs(dt.end - stt.start)),
            )
            stt.speaker = closest_turn.speaker or last_known_speaker

    # 2. Merge consecutive segments from the same speaker
    merged: List[DiarizationTurn] = []
    for stt in stt_segments:
        if not stt.text.strip():
            continue
        speaker = stt.speaker or default_speaker
        if merged and merged[-1].speaker == speaker:
            merged[-1].end = max(merged[-1].end, stt.end)
            merged[-1].text = f"{merged[-1].text} {stt.text.strip()}".strip()
        else:
            merged.append(
                DiarizationTurn(
                    speaker=speaker,
                    start=stt.start,
                    end=stt.end,
                    text=stt.text.strip(),
                )
            )

    return merged


def format_diarized_transcript(turns: List[DiarizationTurn]) -> str:
    """Format diarized turns into clean, readable text with speaker labels and timestamps."""
    lines = []
    for turn in turns:
        if turn.text.strip():
            lines.append(f"{turn.speaker} {turn.format_timestamp()}: {turn.text.strip()}")
    return "\n\n".join(lines)


class SpeakerDiarizer:
    """Offline speaker diarization wrapper using sherpa-onnx."""

    def __init__(
        self,
        num_speakers: Optional[int] = None,
        threshold: float = 0.6,
        speaker_names: Optional[List[str]] = None,
    ):
        self.config = load_config()
        diar_cfg = self.config.get("diarization", {})
        self.num_speakers = num_speakers if num_speakers is not None else diar_cfg.get("default_speakers", 2)
        self.threshold = threshold or diar_cfg.get("threshold", 0.6)
        self.speaker_names = speaker_names or []
        self._diarizer = None

    def ensure_models(self) -> None:
        """Ensure segmentation and embedding ONNX models exist."""
        if not is_diarization_installed():
            print("Diarization models not found locally. Auto-downloading...")
            install_diarization_models()

    def _init_diarizer(self) -> None:
        """Lazy initialization of sherpa-onnx OfflineSpeakerDiarization."""
        if self._diarizer is not None:
            return

        try:
            import sherpa_onnx
        except ImportError:
            raise RuntimeError("sherpa-onnx is not installed.")

        self.ensure_models()
        paths = get_diarization_paths()
        num_threads = min(4, os.cpu_count() or 2)

        seg_config = sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(paths["segmentation"])
            ),
            num_threads=num_threads,
        )

        emb_config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(paths["embedding"]),
            num_threads=num_threads,
        )

        cluster_config = sherpa_onnx.FastClusteringConfig(
            num_clusters=self.num_speakers if self.num_speakers and self.num_speakers > 0 else -1,
            threshold=self.threshold,
        )

        diar_config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
            segmentation=seg_config,
            embedding=emb_config,
            clustering=cluster_config,
        )

        self._diarizer = sherpa_onnx.OfflineSpeakerDiarization(diar_config)

    def diarize_samples(
        self,
        samples: Sequence[float],
        sample_rate: int = 16000,
    ) -> List[DiarizationTurn]:
        """
        Run speaker diarization on 16kHz mono float32 audio samples.
        """
        try:
            self._init_diarizer()
        except Exception as e:
            print(f"Notice: Diarization model initialization skipped ({e}). Falling back to single speaker.")
            duration = len(samples) / float(sample_rate) if sample_rate > 0 else 0.0
            spk = self.speaker_names[0] if self.speaker_names else "Speaker 1"
            return [DiarizationTurn(speaker=spk, start=0.0, end=duration)]

        try:
            result = self._diarizer.process(samples)
            sorted_segments = result.sort_by_start_time()
        except Exception as e:
            print(f"Warning: Diarization process failed ({e}). Falling back to single speaker.")
            duration = len(samples) / float(sample_rate) if sample_rate > 0 else 0.0
            spk = self.speaker_names[0] if self.speaker_names else "Speaker 1"
            return [DiarizationTurn(speaker=spk, start=0.0, end=duration)]

        turns: List[DiarizationTurn] = []
        for seg in sorted_segments:
            speaker_idx = int(seg.speaker)
            if self.speaker_names and speaker_idx < len(self.speaker_names):
                spk_name = self.speaker_names[speaker_idx]
            elif self.speaker_names and len(self.speaker_names) > 0:
                spk_name = self.speaker_names[speaker_idx % len(self.speaker_names)]
            else:
                spk_name = f"Speaker {speaker_idx + 1}"

            turns.append(
                DiarizationTurn(
                    speaker=spk_name,
                    start=float(seg.start),
                    end=float(seg.end),
                )
            )

        return turns
