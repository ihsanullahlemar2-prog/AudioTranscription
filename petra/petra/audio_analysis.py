"""CPU-light audio validation, acoustic metrics, VAD gap detection, and safe chunking."""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import av
import imageio_ffmpeg
import numpy as np

from petra.schema import AudioStats, format_timestamp


@dataclass(frozen=True)
class AudioChunk:
    """Overlapping chunk metadata for long clips."""

    index: int
    path: Path
    start_sec: float
    end_sec: float


def _decode_audio_mono_16k(path: Path) -> tuple[np.ndarray, int, int, str, float]:
    """Decode audio file using PyAV without modifying original file.

    Returns (mono_16k_float32, orig_sample_rate, orig_channels, codec_name, exact_duration_sec).
    """
    with av.open(str(path)) as container:
        audio_streams = [s for s in container.streams if s.type == "audio"]
        if not audio_streams:
            raise ValueError("No audio stream found in file")
        stream = audio_streams[0]
        orig_sr = int(stream.rate or 16000)
        orig_ch = int(stream.channels or 1)
        codec_name = stream.codec_context.name if stream.codec_context else "unknown"

        resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
        chunks: list[np.ndarray] = []
        total_orig_samples = 0

        for frame in container.decode(stream):
            total_orig_samples += frame.samples
            resampled_frames = resampler.resample(frame)
            if not isinstance(resampled_frames, list):
                resampled_frames = [resampled_frames]
            for rf in resampled_frames:
                if rf is not None:
                    arr = rf.to_ndarray().reshape(-1).astype(np.float32)
                    if arr.size > 0:
                        chunks.append(arr)

        # Flush resampler
        for rf in resampler.resample(None):
            if rf is not None:
                arr = rf.to_ndarray().reshape(-1).astype(np.float32)
                if arr.size > 0:
                    chunks.append(arr)

        if not chunks:
            raise ValueError("Decoded audio contains zero samples")

        mono = np.concatenate(chunks)
        exact_duration = float(len(mono)) / 16000.0
        return mono, orig_sr, orig_ch, codec_name, exact_duration


def _detect_speech_frames(samples: np.ndarray, sr: int = 16000, frame_ms: int = 20) -> np.ndarray:
    """Adaptive energy + speech-band ratio VAD distinguishing speech from steady noise."""
    frame_len = int(sr * frame_ms / 1000)
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return np.zeros(0, dtype=bool)

    trimmed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(trimmed**2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms + 1e-9)

    # Speech-band energy ratio (300 - 3400 Hz) using rfft
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / sr)
    spec = np.abs(np.fft.rfft(trimmed * np.hanning(frame_len), axis=1)) ** 2
    total_spec = np.sum(spec, axis=1) + 1e-12
    speech_mask = (freqs >= 300.0) & (freqs <= 3400.0)
    speech_ratio = np.sum(spec[:, speech_mask], axis=1) / total_spec

    # Spectral flatness per frame (speech is less flat than white/fan noise)
    geo_mean = np.exp(np.mean(np.log(spec + 1e-12), axis=1))
    arith_mean = np.mean(spec, axis=1) + 1e-12
    flatness = geo_mean / arith_mean

    # Adaptive noise floor from 15th percentile of frame RMS dB
    noise_floor_db = float(np.percentile(rms_db, 15))
    energy_thresh_db = max(-52.0, noise_floor_db + 7.5)

    # If clip is very quiet overall, allow lower threshold when signal modulation is clear
    if float(np.max(rms_db)) < -40.0:
        energy_thresh_db = max(-60.0, noise_floor_db + 5.0)

    is_speech = (rms_db > energy_thresh_db) & (speech_ratio > 0.35) & (flatness < 0.65)

    # Morphological hang-over smoothing (bridge short <250ms intra-word gaps, drop <80ms spikes)
    min_spike_frames = max(1, int(80 / frame_ms))
    bridge_frames = max(1, int(250 / frame_ms))

    # Bridge short gaps
    smoothed = is_speech.copy()
    i = 0
    while i < n_frames:
        if not smoothed[i]:
            j = i
            while j < n_frames and not smoothed[j]:
                j += 1
            if i > 0 and j < n_frames and (j - i) <= bridge_frames:
                smoothed[i:j] = True
            i = j
        else:
            i += 1

    # Remove tiny isolated spikes
    i = 0
    while i < n_frames:
        if smoothed[i]:
            j = i
            while j < n_frames and smoothed[j]:
                j += 1
            if (j - i) < min_spike_frames:
                smoothed[i:j] = False
            i = j
        else:
            i += 1

    return smoothed


def _find_speech_free_gaps(
    is_speech: np.ndarray, frame_sec: float, total_duration: float
) -> tuple[float, float, list[tuple[float, float]], list[tuple[float, float]]]:
    """Compute leading, trailing, and all speech-free intervals (>5s internal, >10s anywhere)."""
    if len(is_speech) == 0:
        return total_duration, total_duration, [], [(0.0, total_duration)] if total_duration > 10.0 else []

    speech_indices = np.where(is_speech)[0]
    if len(speech_indices) == 0:
        gaps_10 = [(0.0, round(total_duration, 2))] if total_duration > 10.0 else []
        return round(total_duration, 2), round(total_duration, 2), [], gaps_10

    first_speech_idx = int(speech_indices[0])
    last_speech_idx = int(speech_indices[-1])
    leading = first_speech_idx * frame_sec
    trailing = max(0.0, total_duration - (last_speech_idx + 1) * frame_sec)

    gaps_gt_5_internal: list[tuple[float, float]] = []
    gaps_gt_10: list[tuple[float, float]] = []

    if leading > 10.0:
        gaps_gt_10.append((0.0, round(leading, 2)))
    if trailing > 10.0:
        gaps_gt_10.append((round((last_speech_idx + 1) * frame_sec, 2), round(total_duration, 2)))

    # Internal gaps strictly between first and last speech frame
    i = first_speech_idx
    while i <= last_speech_idx:
        if not is_speech[i]:
            j = i
            while j <= last_speech_idx and not is_speech[j]:
                j += 1
            start_s = i * frame_sec
            end_s = j * frame_sec
            gap_len = end_s - start_s
            if gap_len > 10.0:
                gaps_gt_10.append((round(start_s, 2), round(end_s, 2)))
            elif gap_len > 5.0:
                gaps_gt_5_internal.append((round(start_s, 2), round(end_s, 2)))
            i = j
        else:
            i += 1

    gaps_gt_10.sort(key=lambda g: g[0])
    return round(leading, 2), round(trailing, 2), gaps_gt_5_internal, gaps_gt_10


def _detect_discontinuities(samples: np.ndarray, is_speech: np.ndarray, sr: int = 16000) -> list[float]:
    """Detect sudden background floor jumps across non-speech windows (supporting clue for Not one take)."""
    win_sec = 0.5
    win_len = int(sr * win_sec)
    n_wins = len(samples) // win_len
    if n_wins < 4:
        return []

    frames_per_win = max(1, int(win_sec / 0.02))
    win_rms_db: list[float | None] = []
    for w in range(n_wins):
        f_start = w * frames_per_win
        f_end = min(len(is_speech), (w + 1) * frames_per_win)
        if f_end > f_start and np.mean(is_speech[f_start:f_end]) > 0.25:
            win_rms_db.append(None)  # speech-active window; skip noise-floor comparison
        else:
            seg = samples[w * win_len : (w + 1) * win_len]
            rms = float(np.sqrt(np.mean(seg**2) + 1e-12))
            win_rms_db.append(20.0 * math.log10(rms + 1e-9))

    jumps: list[float] = []
    prev_val: float | None = None
    for w, val in enumerate(win_rms_db):
        if val is not None:
            if prev_val is not None and abs(val - prev_val) >= 14.0:
                jumps.append(round(w * win_sec, 2))
            prev_val = val
    return jumps


def analyze_audio_file(path: Path) -> AudioStats:
    """Validate decodability and extract acoustic & VAD statistics from original audio."""
    samples, orig_sr, orig_ch, codec_name, duration_sec = _decode_audio_mono_16k(path)

    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(samples**2) + 1e-12))
    peak_dbfs = round(20.0 * math.log10(max(peak, 1e-9)), 2)
    rms_dbfs = round(20.0 * math.log10(max(rms, 1e-9)), 2)
    clipping_ratio = round(float(np.mean(np.abs(samples) >= 0.985)), 6)

    frame_ms = 20
    frame_sec = frame_ms / 1000.0
    is_speech = _detect_speech_frames(samples, sr=16000, frame_ms=frame_ms)
    speech_dur = round(float(np.sum(is_speech)) * frame_sec, 2)

    leading, trailing, gaps_5, gaps_10 = _find_speech_free_gaps(
        is_speech, frame_sec=frame_sec, total_duration=duration_sec
    )
    all_gaps = [leading, trailing] + [e - s for s, e in gaps_5 + gaps_10]
    max_gap = round(max(all_gaps) if all_gaps else 0.0, 2)
    discontinuities = _detect_discontinuities(samples, is_speech, sr=16000)

    return AudioStats(
        duration_seconds=round(duration_sec, 3),
        duration_formatted=format_timestamp(duration_sec),
        sample_rate=orig_sr,
        channels=orig_ch,
        codec=codec_name,
        decodable=True,
        peak_dbfs=peak_dbfs,
        rms_dbfs=rms_dbfs,
        clipping_ratio=clipping_ratio,
        leading_silence_sec=leading,
        trailing_silence_sec=trailing,
        max_speech_free_gap_sec=max_gap,
        speech_free_gaps_gt_5s=gaps_5,
        speech_free_gaps_gt_10s=gaps_10,
        speech_duration_sec=speech_dur,
        discontinuity_timestamps=discontinuities,
    )


def slice_and_amplify_wav(
    source_path: Path,
    out_wav: Path,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    gain_factor: float = 4.0,
    target_peak: float = 0.92,
) -> Path:
    """Extract a timestamp window to 16kHz WAV with peak-safe amplification (2x-6x)."""
    import soundfile as sf

    samples, _, _, _, duration_sec = _decode_audio_mono_16k(source_path)
    sr = 16000
    s_idx = max(0, int(round(start_sec * sr)))
    e_idx = len(samples) if end_sec is None else min(len(samples), int(round(end_sec * sr)))
    segment = samples[s_idx:e_idx]
    if segment.size == 0:
        raise ValueError(f"Empty audio slice [{start_sec}s, {end_sec}s] for {source_path}")

    peak = float(np.max(np.abs(segment)))
    if peak > 1e-7:
        safe_gain = min(gain_factor, target_peak / peak)
        segment = np.clip(segment * safe_gain, -0.99, 0.99)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), segment.astype(np.float32), sr, subtype="PCM_16")
    return out_wav


def create_overlapping_chunks(
    source_path: Path,
    work_dir: Path,
    duration_seconds: float,
    chunk_duration_seconds: int = 600,
    overlap_seconds: int = 10,
) -> list[AudioChunk]:
    """Split long audio into overlapping 16kHz WAV chunks for model limits without touching original."""
    work_dir.mkdir(parents=True, exist_ok=True)
    if duration_seconds <= chunk_duration_seconds:
        return [AudioChunk(index=0, path=source_path, start_sec=0.0, end_sec=duration_seconds)]

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    step = max(30, chunk_duration_seconds - overlap_seconds)
    chunks: list[AudioChunk] = []
    start = 0.0
    idx = 0
    while start < duration_seconds:
        end = min(duration_seconds, start + chunk_duration_seconds)
        out_path = work_dir / f"{source_path.stem}_chunk_{idx:03d}.wav"
        cmd = [
            ffmpeg_exe,
            "-y",
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{(end - start):.3f}",
            "-i",
            str(source_path),
            "-ac",
            "1",
            "-ar",
            "16000",
            str(out_path),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        chunks.append(AudioChunk(index=idx, path=out_path, start_sec=start, end_sec=end))
        if end >= duration_seconds:
            break
        start += step
        idx += 1
    return chunks
